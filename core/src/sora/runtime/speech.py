from __future__ import annotations

import asyncio
import base64
import logging
from collections import deque
from collections.abc import Awaitable, Callable
from typing import Any

from sora.capability.output_filter import blocked_reason
from sora.ports.voice import StreamingSentenceSplitter, stream_synthesis

logger = logging.getLogger(__name__)

EmitFn = Callable[[str, dict[str, Any]], Awaitable[None]]
StyleFn = Callable[[], Awaitable[str | None]]

#: 一句话短于这个长度就先攒着，免得「嗯。」单独占一次合成请求。够长就立刻
#: 放出去——首句先说是流式合成的全部意义。
SPEECH_MIN_SENTENCE_CHARS = 6


class SpeechPipeline:
    """把模型文本按句子送去合成，并按顺序把音频帧交给壳。

    一条回复可能很长。等到整段文本到齐才发起合成，会让「她开口」多等一整段
    生成时间（R0 的读数里是 1.0–1.1 秒）。这里在文本边到边到达时就切句：第一
    句一完整就发起合成，后面的句子排队跟上。合成严格串行（一个消费者），所以
    帧的 ``sequence`` 天然有序，壳不需要重排。

    失败不抛给回合：TTS 掉线时她继续说话只是没有声音，回合和记忆都不受影响。
    """

    def __init__(
        self,
        synthesizer: Any,
        emit: EmitFn,
        *,
        style_provider: StyleFn | None = None,
        min_len: int = SPEECH_MIN_SENTENCE_CHARS,
        max_len: int = 80,
        #: 同时在飞的合成句数。串行合成时一条九句的回复要九次往返，整段说完的
        #: 时刻被拉长；并发之后首句仍然最早出声，后续句子已经在上游合成。
        #: 上限是为了不让一次长回复把所有句子同时打给 provider。
        max_inflight: int = 3,
    ) -> None:
        if isinstance(max_inflight, bool) or not isinstance(max_inflight, int):
            raise ValueError("max_inflight must be an integer")
        if max_inflight <= 0:
            raise ValueError("max_inflight must be positive")
        self._synthesizer = synthesizer
        self._emit = emit
        self._max_inflight = max_inflight
        #: 正在合成的任务。取消时要一起收掉：只取消消费者会留下
        #: "Task was destroyed but it is pending"。
        self._inflight: set[asyncio.Task[list[Any]]] = set()
        #: 送进合成的句序号。它与发帧序号分开：并发合成时两者不再同步推进。
        self._dispatched = 0
        self._style_provider = style_provider
        self._splitter = StreamingSentenceSplitter(max_len=max_len, min_len=min_len)
        self._queue: asyncio.Queue[tuple[str, str] | None] = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None
        #: 一旦启动就不再允许第二次启动：wait() 会把 _task 清空，用 _task 判
        #: 「已启动」会让第二次 start() 通过、而管道状态没有重置。
        self._started = False
        self._run_id = ""
        self._conversation_id = ""
        self._sequence = 0
        self._synthesized = 0
        #: 播出前被拦下的句子数。它与 failure 是两件事：失败是没做成，
        #: 拦截是判定不该做。
        self._filtered = 0
        self._failure: str | None = None
        self._closed = False
        self._stopped = False

    def start(self, *, run_id: str, conversation_id: str) -> None:
        if self._started:
            raise RuntimeError("speech pipeline already started")
        self._started = True
        self._run_id = run_id
        self._conversation_id = conversation_id
        self._task = asyncio.get_running_loop().create_task(
            self._consume(), name="speech-pipeline"
        )

    async def feed(self, text: str, *, message_id: str) -> None:
        """Take one more text delta; complete sentences go out immediately."""

        if self._closed:
            return
        if self._task is None:
            raise RuntimeError("speech pipeline not started")
        for sentence in self._splitter.feed(text):
            self._queue.put_nowait((sentence, message_id))

    async def flush(self, *, message_id: str) -> None:
        """The text stream ended: release whatever is still buffered."""

        if self._closed:
            return
        if self._task is None:
            raise RuntimeError("speech pipeline not started")
        for sentence in self._splitter.flush():
            self._queue.put_nowait((sentence, message_id))

    def close(self) -> None:
        """No more text: let the consumer drain what it already has, then exit.

        回合的 ``finally`` 不等它——一条三句的回复要合成十一秒，让回合终态等
        语音是不对的；音频自己走完，壳按帧播。
        """

        if self._closed:
            return
        self._closed = True
        if self._task is not None:
            self._queue.put_nowait(None)

    def cancel(self) -> None:
        """Barge-in: drop queued sentences and stop the consumer."""

        self._closed = True
        self._stopped = True
        while True:
            try:
                self._queue.get_nowait()
            except asyncio.QueueEmpty:
                break
        for task in list(self._inflight):
            task.cancel()
        if self._task is not None:
            # 取消的投递发生在下一个 await 点：这里保留引用，让 wait() 真的等到
            # 消费者结束，而不是把任务丢给事件循环去回收。
            self._task.cancel()

    async def wait(self) -> None:
        """Await the consumer (tests and the baseline script use this)."""

        task = self._task
        if task is not None:
            await asyncio.gather(task, return_exceptions=True)
            self._task = None

    @property
    def failure(self) -> str | None:
        return self._failure

    @property
    def synthesized(self) -> int:
        return self._synthesized

    @property
    def filtered(self) -> int:
        return self._filtered

    async def _consume(self) -> None:
        # 有界并发（G2）：同时在飞 max_inflight 句，但帧严格按句子顺序发出。
        # 首句仍然最早出声；后续句子的往返与播放重叠，整段说完的时刻因此前移。
        # 发帧序号只在真正发出时递增，壳侧因此不需要重排。
        pending: deque[tuple[str, str, asyncio.Task[list[Any]]]] = deque()
        try:
            while True:
                item = await self._queue.get()
                if item is None or self._stopped:
                    break
                sentence, message_id = item
                # 播出前过滤（G6）：判定在派发之前，被拦下的句子不占在飞名额。
                blocked = blocked_reason(sentence)
                if blocked is not None:
                    self._filtered += 1
                    logger.warning("outgoing sentence blocked: %s", blocked)
                    continue
                task = asyncio.get_running_loop().create_task(
                    self._synthesize(sentence, message_id),
                    name="speech-synthesize",
                )
                self._inflight.add(task)
                pending.append((sentence, message_id, task))
                while len(pending) >= self._max_inflight and not self._stopped:
                    await self._emit_head(pending)
            while pending and not self._stopped:
                await self._emit_head(pending)
        finally:
            # 消费者被取消时把它派出去的合成一起收掉，不留悬空任务。
            leftover = [task for _s, _m, task in pending]
            for task in leftover:
                task.cancel()
            if leftover:
                await asyncio.gather(*leftover, return_exceptions=True)
            self._inflight.clear()

    async def _emit_head(
        self, pending: deque[tuple[str, str, asyncio.Task[list[Any]]]]
    ) -> None:
        """等队首那句合成完，再把它整句的帧按序发出去。"""

        _sentence, message_id, task = pending.popleft()
        self._inflight.discard(task)
        try:
            frames = await task
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - a dead TTS must not fail the turn
            self._failure = str(exc)
            logger.warning("speech synthesis failed: %s", type(exc).__name__)
            return
        for frame in frames:
            if self._stopped:
                return
            try:
                await self._emit_frame(frame, message_id)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - 壳侧通道已断，继续排队只会重复失败
                logger.warning("voice.audio emit failed", exc_info=True)
                self._stopped = True
                return

    async def _synthesize(self, sentence: str, message_id: str) -> list[Any]:
        """合成一句，把整句的帧攒下来交给发帧那一侧。"""

        utterance_id = f"{self._run_id}-{message_id[-8:]}-{self._dispatched}"
        self._dispatched += 1
        style = None
        if self._style_provider is not None:
            try:
                style = await self._style_provider()
            except Exception:  # noqa: BLE001 - style is an enrichment, never a dependency
                logger.warning("speech style unavailable", exc_info=True)
                style = None
        frames: list[Any] = []
        async for frame in stream_synthesis(
            self._synthesizer,
            text=sentence,
            utterance_id=utterance_id,
            style_instruction=style,
        ):
            frames.append(frame)
        return frames

    async def _emit_frame(self, frame: Any, message_id: str) -> None:
        payload: dict[str, Any] = {
            "run_id": self._run_id,
            "conversation_id": self._conversation_id,
            "message_id": message_id,
            "utterance_id": frame.utterance_id,
            "sequence": self._sequence,
            "audio_base64": base64.b64encode(frame.pcm).decode("ascii"),
            "encoding": frame.sample_format,
            "sample_rate": frame.sample_rate,
            "is_final": bool(frame.is_final),
        }
        await self._emit("voice.audio", payload)
        self._sequence += 1
        if frame.is_final:
            self._synthesized += 1