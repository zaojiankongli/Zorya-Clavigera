/* Generated from sora.protocol.Envelope. Do not edit by hand. */

export interface Envelope {
  v?: number;
  revision?: number;
  type: string;
  id?: string;
  conversation_id?: string | null;
  run_id?: string | null;
  seq?: number;
  state_revision?: number;
  payload?: Record<string, unknown>;
}

export const PROTOCOL_V = 1 as const;
export const PROTOCOL_REVISION = 0 as const;
export type CommandType = 'hello' | 'health.get' | 'auth';
export type EventType = 'hello.ack' | 'health.state' | 'error';
