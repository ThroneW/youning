export type MoodTag = "warm" | "lively" | "thoughtful" | "gentle_concern" | "listening";
export type DialogueMode = "empathy" | "unpack" | "decide" | "daily" | "crisis_care";
export type RiskLevel = "none" | "watch" | "crisis";
export type RelationStyle = "senior_sister" | "junior_sister";
export type CommPreference = "listen_first" | "balanced" | "gentle_direct";
export type MemoryType = "event" | "fact" | "preference" | "relationship" | "milestone";

export interface User {
  id: string;
  email: string;
  nickname: string;
  created_at: string | null;
}

export interface Persona {
  id: string;
  slug: string;
  name: string;
  tagline: string;
  description: string;
  style_presets: Record<string, { label: string; desc: string }>;
  avatar_states: Record<string, { label: string; tone: string; sprite: string | null }>;
  voice_config: { provider: string | null; voice_id: string | null; enabled: boolean };
  is_active: boolean;
}

export interface UserProfile {
  user_id: string;
  persona_id: string;
  persona_slug: string | null;
  persona_name: string | null;
  preferred_name: string;
  life_stage: string;
  relation_style: RelationStyle;
  comm_preference: CommPreference;
  onboarding_completed: boolean;
  core_topics: string[];
  key_people: string[];
  goals: string[];
  updated_at: string | null;
}

export interface Conversation {
  id: string;
  user_id: string;
  persona_id: string;
  persona_name: string | null;
  title: string;
  running_summary: string;
  last_message_at: string | null;
  created_at: string | null;
  updated_at: string | null;
}

export interface ChoiceOption {
  id: string;
  label: string;
}

export interface ChoicePillsCard {
  type: "choice_pills";
  prompt?: string;
  allow_free_text?: boolean;
  options: ChoiceOption[];
}

export interface CrisisContact {
  name: string;
  phone: string;
  desc: string;
}

export interface CrisisHelpCard {
  type: "crisis_help";
  title: string;
  subtitle: string;
  contacts: CrisisContact[];
}

export interface ReflectionCard {
  type: "reflection_card";
  title: string;
  facts: string;
  amplified_worry: string;
  underlying_need: string;
  gentle_reframe: string;
  memory_summary?: string;
}

export interface DecisionOptionItem {
  name: string;
  pros: string;
  concern: string;
}

export interface DecisionCard {
  type: "decision_card";
  title: string;
  dilemma: string;
  core_values: string[];
  options: DecisionOptionItem[];
  min_experiment: string;
  memory_summary?: string;
}

export type UiCard = ChoicePillsCard | CrisisHelpCard | ReflectionCard | DecisionCard;

export interface Message {
  id: string;
  conversation_id: string;
  reply_to_message_id?: string | null;
  client_msg_id?: string | null;
  role: "user" | "assistant";
  content: string;
  status: "streaming" | "completed" | "interrupted";
  status_text?: string;
  mode?: DialogueMode | null;
  mood_tag?: MoodTag | null;
  user_emotion?: string | null;
  risk_level?: RiskLevel;
  ui_payload?: UiCard | null;
  created_at?: string | null;
}

export interface UserMemory {
  id: string;
  memory_type: MemoryType;
  content: string;
  emotion_tag: string;
  importance: number;
  happened_at: string | null;
  source_message_id: string | null;
  has_embedding: boolean;
  created_at: string | null;
  updated_at: string | null;
}

export type GraphEntityType = "User" | "Person" | "Goal" | "Situation" | "Emotion" | "Coping";

export interface MemoryGraphNode {
  id: string;
  name: string;
  entity_type: GraphEntityType;
  degree: number;
}

export interface MemoryGraphEdge {
  source: string;
  target: string;
  relation: string;
  relation_label: string;
  weight: number;
  evidence: string;
}

export interface MemoryGraphData {
  enabled: boolean;
  nodes: MemoryGraphNode[];
  edges: MemoryGraphEdge[];
}
