/* Generated from sora.protocol.Envelope. Do not edit by hand. */

export interface Envelope {
  v?: number;
  revision?: number;
  type: string;
  id?: string;
  reply_to?: string | null;
  conversation_id?: string | null;
  run_id?: string | null;
  seq?: number;
  state_revision?: number;
  payload?: Record<string, unknown>;
}

export const PROTOCOL_V = 1 as const;
export const PROTOCOL_REVISION = 0 as const;
export type CommandType = 'hello' | 'health.get' | 'auth' | 'onboarding.status' | 'onboarding.set_vault' | 'onboarding.set_nickname' | 'onboarding.skip_nickname' | 'onboarding.ack_capabilities' | 'onboarding.complete' | 'presentation.set' | 'presentation.reset' | 'presentation.get' | 'conversation.send' | 'conversation.cancel' | 'conversation.history' | 'tool.save_note' | 'tool.propose' | 'tool.approve' | 'tool.reject' | 'tool.manifest' | 'core.snapshot' | 'model.profiles' | 'memory.search' | 'memory.forget' | 'memory.explain' | 'memory.working' | 'entity.resolve' | 'attention.get' | 'metacog.claims' | 'project.create' | 'project.append' | 'project.get' | 'project.list' | 'project.status' | 'project.question.add' | 'project.question.status' | 'project.decision.add' | 'project.next_step.set' | 'project.companion.consent' | 'project.step.execute' | 'project.step.get' | 'project.step.cancel' | 'project.step.retry' | 'project.step.list' | 'evidence.recent' | 'life.status' | 'agreement.list' | 'agreement.add' | 'agreement.supersede' | 'index.drain' | 'index.rebuild' | 'index.stats' | 'emotion.get' | 'mood.get' | 'relationship.get' | 'identity.get' | 'goal.create' | 'goal.list' | 'goal.advance' | 'goal.status' | 'initiative.list' | 'initiative.decide' | 'initiative.arbitrate' | 'autonomy.status' | 'autonomy.configure' | 'vault.status' | 'vault.unlock' | 'vault.lock' | 'joint.propose' | 'joint.ack' | 'joint.status' | 'copresence.start' | 'copresence.end' | 'copresence.status' | 'shared.activity.start' | 'shared.activity.contribute' | 'shared.activity.status' | 'shared.activity.pause' | 'shared.activity.resume' | 'culture.meme.list' | 'culture.meme.add' | 'inner.list' | 'inner.share' | 'inner.hide' | 'world.interest.list' | 'world.claim.list' | 'skill.list' | 'sim.plan' | 'sim.list' | 'temporal.landmark.list' | 'temporal.landmark.add' | 'reflection.list' | 'reflection.induct' | 'reflection.candidates' | 'reflection.promote' | 'reflection.reject' | 'retention.apply' | 'voice.profiles' | 'voice.speak' | 'voice.transcribe' | 'voice.omni.start' | 'voice.omni.send_audio' | 'voice.omni.interrupt' | 'voice.omni.close' | 'capabilities.list' | 'care.pref.list' | 'care.resource.list' | 'identity.snapshot' | 'identity.drift' | 'identity.history' | 'identity.compare' | 'identity.revert' | 'backup.create' | 'backup.list' | 'backup.verify' | 'backup.restore' | 'backup.inspect' | 'lineage.get' | 'lineage.fork' | 'lineage.retire' | 'fork.detect' | 'migration.prepare' | 'migration.verify' | 'diag.get';
export type EventType = 'hello.ack' | 'health.state' | 'onboarding.state' | 'presentation.state' | 'conversation.ack' | 'conversation.delta' | 'conversation.message' | 'conversation.run_state' | 'conversation.history_state' | 'tool.result' | 'tool.approval_required' | 'core.snapshot_state' | 'model.profiles_state' | 'memory.state' | 'cognition.state' | 'project.state' | 'life.state' | 'agreement.state' | 'index.state' | 'emotion.state' | 'relationship.state' | 'goal.state' | 'initiative.state' | 'initiative.surface' | 'vault.state' | 'joint.state' | 'copresence.state' | 'culture.state' | 'inner.state' | 'world.state' | 'skill.state' | 'sim.state' | 'temporal.state' | 'reflection.state' | 'voice.state' | 'care.state' | 'identity.state' | 'backup.state' | 'lineage.state' | 'migration.state' | 'diag.state' | 'error';
