<script setup lang="ts">
import { onUnmounted, ref } from "vue";
import { Mic, Play, Square, X, RefreshCw } from "@lucide/vue";
import { AudioProbe } from "../audio/probe";
const probe = new AudioProbe();
const audio = ref(probe.snapshot());
const stop = probe.subscribe((state) => { audio.value = state; });
onUnmounted(() => { stop(); probe.dispose(); });
</script>
<template>
  <section class="settings-section">
    <div class="section-heading"><h3>音频设备</h3><button class="icon-button ghost" title="刷新设备" aria-label="刷新设备" @click="probe.listDevices()"><RefreshCw :size="16" /></button></div>
    <select aria-label="输入设备" :value="audio.selectedDeviceId ?? ''" @change="probe.selectDevice(($event.target as HTMLSelectElement).value)"><option value="">系统默认麦克风</option><option v-for="device in audio.devices.filter(d => d.kind === 'audioinput')" :key="device.deviceId" :value="device.deviceId">{{ device.label }}</option></select>
    <div class="audio-controls row"><button class="icon-button" title="录音测试" aria-label="录音测试" :disabled="audio.phase === 'recording' || audio.phase === 'requesting'" @click="probe.startRecording()"><Mic :size="17" /></button><button class="icon-button" title="停止录音" aria-label="停止录音" :disabled="audio.phase !== 'recording'" @click="probe.stopRecording()"><Square :size="17" /></button><button class="icon-button" title="播放测试录音" aria-label="播放测试录音" :disabled="!audio.hasClip || audio.phase === 'playing'" @click="probe.playClip()"><Play :size="17" /></button><button class="icon-button ghost" title="取消音频测试" aria-label="取消音频测试" @click="probe.cancelRecording(); probe.stopPlayback()"><X :size="17" /></button><meter min="0" max="1" :value="audio.level" aria-label="麦克风电平" /></div>
    <p v-if="audio.error" class="error">{{ audio.error }}</p>
  </section>
</template>
<style scoped>
.audio-controls { margin-top: 12px; align-items: center; }
meter { width: 100%; min-width: 30px; }
</style>
