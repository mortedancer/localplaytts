import type {
  Character,
  DiffChange,
  GenerationJob,
  Line,
  Mix,
  Project,
  ProjectDetail,
  QueueLogEntry,
  Scene,
  Act,
  SystemStatus,
  Track,
  Voice,
  XAIRequestLog,
  XaiSettings,
} from '@/types/models';

const SETTINGS = {
  default_temperature: 0.65,
  default_top_p: 0.9,
  default_speed: 0.92,
  default_seed: 424242,
};

export const SYSTEM_STATUS: SystemStatus = {
  offline: true,
  gpu_name: 'нет данных',
  vram_used_gb: 12.0,
  vram_total_gb: 16.0,
  temperature_c: 58,
  engine_version: '1.2.0',
  engine_status: 'Работает',
  workers_active: 2,
  disk_free_gb: 2.4,
  disk_total_gb: 12,
};

/** Demo hardware matches the mockups. Live values come from the backend on the maintainer's PC. */
export const QUEUE_STATUS = {
  vram_used_gb: 9.2,
  vram_total_gb: 12,
  gpu_name: 'нет данных',
};

export const PROJECTS: Project[] = [
  {
    id: 'cherry',
    name: 'Вишнёвый сад',
    created_at: '2025-05-20T10:00:00Z',
    updated_at: '2025-05-24T14:32:00Z',
    settings: SETTINGS,
    xai_token_usage_total: 18400,
    xai_cost_total: 0.42,
    description: 'Постановка «Вишнёвый сад» А.П. Чехова. Пьеса в четырёх действиях.',
    scene_count: 8,
    character_count: 12,
    scenes_done: 8,
    generation_status: 'ready',
    generation_progress: 100,
    icon: 'theater',
    filename: 'Вишнёвый сад.lptts',
  },
  {
    id: 'hamlet',
    name: 'Гамлет',
    created_at: '2025-05-18T12:00:00Z',
    updated_at: '2025-05-23T19:08:00Z',
    settings: SETTINGS,
    xai_token_usage_total: 12100,
    xai_cost_total: 0.31,
    description: 'Трагедия У. Шекспира.',
    scene_count: 5,
    character_count: 9,
    scenes_done: 3,
    generation_status: 'generating',
    generation_progress: 62,
    icon: 'skull',
    filename: 'Гамлет.lptts',
  },
  {
    id: 'seagull',
    name: 'Чайка',
    created_at: '2025-05-15T09:00:00Z',
    updated_at: '2025-05-22T11:47:00Z',
    settings: SETTINGS,
    xai_token_usage_total: 9800,
    xai_cost_total: 0.28,
    description: 'Комедия А.П. Чехова.',
    scene_count: 6,
    character_count: 7,
    scenes_done: 6,
    generation_status: 'ready',
    generation_progress: 100,
    icon: 'bird',
    filename: 'Чайка.lptts',
  },
];

const acts: Act[] = [
  { id: 'act1', project_id: 'cherry', title: 'Акт 1', order: 1 },
  { id: 'act2', project_id: 'cherry', title: 'Акт 2', order: 2 },
];

const scenes: Scene[] = [
  { id: 's1', project_id: 'cherry', act_id: 'act1', title: 'Сцена 1', order: 1 },
  { id: 's2', project_id: 'cherry', act_id: 'act1', title: 'Сцена 2', order: 2 },
  { id: 's3', project_id: 'cherry', act_id: 'act2', title: 'Сцена 3', order: 3 },
];

function vp(name: string, voice_id: string, extras: Partial<import('@/types/models').VoiceProfile> = {}) {
  return {
    voice_id,
    name,
    seed: 12345,
    temperature: 0.75,
    top_p: 0.9,
    rate: 0.95,
    pitch: 0,
    reference_audio_path: extras.reference_audio_path ?? null,
    reference_transcript: extras.reference_transcript ?? null,
    ...extras,
  };
}

const characters: Character[] = [
  {
    id: 'ranevskaya',
    project_id: 'cherry',
    name: 'Раневская',
    voice_profile: vp('Женский тёплый', 'v-warm-f', { reference_audio_path: 'ranevskaya_reference.wav', seed: 12345, temperature: 0.75, rate: 0.95 }),
    default_instruct: 'говори с лёгкой грустью и аристократической интонацией',
    color: '#A78BFA',
    description: 'Аристократка, ироничная, с лёгкой грустью',
    default_emotion: 'грусть',
    line_count: 32,
  },
  {
    id: 'gaev',
    project_id: 'cherry',
    name: 'Гаев',
    voice_profile: vp('Мужской баритон', 'v-baritone'),
    default_instruct: 'говори спокойно, немного старомодно',
    color: '#5B9FFF',
    description: 'Брат Раневской, мягкий, рассеянный',
    default_emotion: 'спокойно',
    line_count: 28,
  },
  {
    id: 'lopakhin',
    project_id: 'cherry',
    name: 'Лопахин',
    voice_profile: vp('Мужской баритон', 'v-baritone'),
    default_instruct: 'говори деловито, уверенно',
    color: '#4ECD8A',
    description: 'Купец, практичный, прямой',
    default_emotion: 'деловито',
    line_count: 19,
  },
  {
    id: 'varya',
    project_id: 'cherry',
    name: 'Варя',
    voice_profile: vp('Женский тёплый', 'v-warm-f'),
    default_instruct: 'говори сдержанно, тревожно',
    color: '#E89A4A',
    description: 'Приёмная дочь, хозяйственная',
    default_emotion: 'тревожно',
    line_count: 15,
  },
  {
    id: 'dunyasha',
    project_id: 'cherry',
    name: 'Дуняша',
    voice_profile: vp('Детский', 'v-child'),
    default_instruct: 'говори легко, немного плаксиво',
    color: '#E879A9',
    description: 'Горничная',
    default_emotion: 'плаксиво',
    line_count: 8,
  },
  {
    id: 'trofimov',
    project_id: 'cherry',
    name: 'Трофимов',
    voice_profile: vp('Мужской баритон', 'v-baritone'),
    default_instruct: 'говори вдохновенно, немного наивно',
    color: '#5EC8D8',
    description: 'Студент, вечный',
    default_emotion: 'вдохновенно',
    line_count: 10,
  },
];

function L(
  id: string,
  character_id: string | null,
  marked: string,
  status: Line['status'],
  extra: Partial<Line> = {},
): Line {
  const original = marked
    .replace(/\[[^\]]+\]/g, '')
    .replace(/<\/?\s*break[^>]*>/gi, '')
    .replace(/<\s*\/\s*>/g, '')
    .replace(/\s+/g, ' ')
    .trim();
  return {
    id,
    scene_id: extra.scene_id ?? 's1',
    character_id,
    original_text: extra.original_text ?? original,
    marked_text: marked,
    params: extra.params ?? {},
    audio_path: status === 'ready' ? `audio/${id}.wav` : null,
    status,
    seed: extra.seed ?? (status === 'ready' ? 424242 : null),
    markup_source: extra.markup_source ?? 'local',
    line_type: extra.line_type ?? (character_id ? 'speech' : 'pause'),
    order: extra.order ?? 0,
    duration_sec: extra.duration_sec ?? (status === 'ready' ? 2.3 : null),
    note: extra.note ?? '',
    updated_at: extra.updated_at ?? (status === 'ready' ? '2025-05-21T14:32:00Z' : null),
  };
}

const lines: Line[] = [
  L('l1', 'ranevskaya', 'Раневская: [устало, сквозь слёзы]', 'ready', { order: 1, line_type: 'speech', duration_sec: 1.2, original_text: 'Раневская:' }),
  L('l2', 'ranevskaya', 'Пришёл... Наконец-то ты пришёл.', 'ready', { order: 2, duration_sec: 2.8, original_text: 'Пришёл... Наконец-то ты пришёл.' }),
  L('l3', null, '</> [пауза:1.2]', 'ready', { order: 3, line_type: 'pause', duration_sec: 1.2, original_text: '' }),
  L('l4', 'gaev', 'Гаев: [спокойно, но с горечью]', 'ready', { order: 4, duration_sec: 1.0, original_text: 'Гаев:' }),
  L('l5', 'gaev', 'Да, сестра. Видишь, жизнь-то как поворачивается.', 'ready', { order: 5, duration_sec: 3.1 }),
  L('l6', null, '</> [пауза:0.8]', 'ready', { order: 6, line_type: 'pause', duration_sec: 0.8, original_text: '' }),
  L('l7', 'ranevskaya', 'Раневская: [тихо]', 'ready', { order: 7, duration_sec: 0.8, original_text: 'Раневская:' }),
  L('l8', 'ranevskaya', 'Я так устала, Леонид... Так устала.', 'ready', { order: 8, duration_sec: 2.7, note: 'Фраза сказана тихо, с выдохом. Важна усталость и надлом.' }),
  L('l9', 'lopakhin', 'Лопахин: [деловито]', 'pending', { order: 9, duration_sec: null, original_text: 'Лопахин:' }),
  L('l10', 'lopakhin', 'Имение продаётся. Нужно решить.', 'pending', { order: 10 }),
  L('l11', 'varya', 'Варя: [испуганно, тихо]', 'ready', { order: 11, duration_sec: 1.1, original_text: 'Варя:' }),
  L('l12', 'varya', 'Как же так... Куда же мы?', 'ready', { order: 12, duration_sec: 2.0 }),
  L('l13', null, '</> [пауза:1.5]', 'ready', { order: 13, line_type: 'pause', duration_sec: 1.5, original_text: '' }),
  L('l14', 'dunyasha', 'Дуняша: [плаксиво]', 'pending', { order: 14, duration_sec: null, original_text: 'Дуняша:' }),
  L('l15', 'dunyasha', 'Барыня, а барыня... А как же мы?', 'queued', { order: 15 }),
  L('l16', null, '</> [пауза:1.0]', 'generating', { order: 16, line_type: 'pause', duration_sec: 1.0, original_text: '' }),
  // Preview / act 2 scene 3 (image 41)
  L('l17', 'ranevskaya', 'Если против меня верь — что ж...', 'ready', { order: 17, scene_id: 's3', duration_sec: 2.6 }),
  L('l18', 'lopakhin', 'Против вас не мира, а жизнь.', 'ready', { order: 18, scene_id: 's3', duration_sec: 2.1 }),
  L('l19', 'ranevskaya', 'Ах, жизнь... Она проходит.', 'ready', { order: 19, scene_id: 's3', duration_sec: 2.4 }),
  L('l20', 'ranevskaya', 'Я так устала...', 'ready', { order: 20, scene_id: 's3', duration_sec: 2.3, seed: 424242, note: 'Фраза сказана тихо, с выдохом. Важна усталость и надлом.', params: { emotion: 'грусть, усталость' } }),
  L('l21', 'dunyasha', 'Пора идти, барыня.', 'ready', { order: 21, scene_id: 's3', duration_sec: 1.7 }),
  L('l22', 'ranevskaya', 'Да, да... Иду.', 'ready', { order: 22, scene_id: 's3', duration_sec: 1.9 }),
  L('l23', 'lopakhin', 'Вишнёвый сад продан.', 'ready', { order: 23, scene_id: 's3', duration_sec: 2.2 }),
  // Character profile extras
  L('l24', 'ranevskaya', 'Как же скучно, mon cher...', 'ready', { order: 24, scene_id: 's2', duration_sec: 2.4, updated_at: '2025-05-21T14:32:00Z' }),
  L('l25', 'ranevskaya', 'В этом доме каждый звук имеет значение.', 'ready', { order: 25, scene_id: 's2', duration_sec: 2.8, updated_at: '2025-05-21T14:33:00Z' }),
  L('l26', 'ranevskaya', 'Вынуждена заметить, это не самое остроумное.', 'ready', { order: 26, scene_id: 's2', duration_sec: 2.5, updated_at: '2025-05-21T14:34:00Z' }),
  L('l27', 'ranevskaya', 'Ах, молодость... Она так быстро проходит.', 'pending', { order: 27, scene_id: 's2' }),
  L('l28', 'ranevskaya', 'Я сказала то, что думаю.', 'error', { order: 28, scene_id: 's2', updated_at: '2025-05-21T14:30:00Z' }),
];

function clip(id: string, track_id: string, name: string, start: number, dur: number, color: string, volume = 0.75) {
  return { id, track_id, name, start_time: start, duration: dur, volume, pan: 0, fade_in_ms: 40, fade_out_ms: 40, eq_low: 2, eq_mid: -1, eq_high: 1.5, line_id: null as string | null, color };
}

const tracks: Track[] = [
  {
    id: 't-ranevskaya', project_id: 'cherry', type: 'voice', audio_path: null, volume: 0.5, pan: 0, start_time: 0,
    name: 'Раневская', character_id: 'ranevskaya', color: '#8B6CF0', muted: false, solo: false,
    clips: [
      clip('c1', 't-ranevskaya', 'Диалог 01', 8, 18, '#8B6CF0'),
      clip('c2', 't-ranevskaya', 'Диалог 02', 70, 22, '#8B6CF0', 0.6),
      clip('c3', 't-ranevskaya', 'Диалог 03', 175, 16, '#8B6CF0'),
      clip('c4', 't-ranevskaya', 'Диалог 04', 255, 16, '#8B6CF0'),
    ],
  },
  {
    id: 't-lopakhin', project_id: 'cherry', type: 'voice', audio_path: null, volume: 0.38, pan: 0, start_time: 0,
    name: 'Лопахин', character_id: 'lopakhin', color: '#4ECD8A', muted: false, solo: false,
    clips: [
      clip('c5', 't-lopakhin', 'Диалог 01', 5, 20, '#4ECD8A'),
      clip('c6', 't-lopakhin', 'Диалог 02', 95, 20, '#4ECD8A'),
      clip('c7', 't-lopakhin', 'Диалог 03', 200, 18, '#4ECD8A'),
    ],
  },
  {
    id: 't-trofimov', project_id: 'cherry', type: 'voice', audio_path: null, volume: 0.45, pan: 0, start_time: 0,
    name: 'Трофимов', character_id: 'trofimov', color: '#5EC8D8', muted: false, solo: false,
    clips: [
      clip('c8', 't-trofimov', 'Диалог 01', 12, 16, '#5EC8D8'),
      clip('c9', 't-trofimov', 'Диалог 02', 110, 22, '#5EC8D8'),
      clip('c10', 't-trofimov', 'Диалог 03', 215, 28, '#5EC8D8'),
    ],
  },
  {
    id: 't-music', project_id: 'cherry', type: 'music', audio_path: 'music/night.mp3', volume: 0.32, pan: 0, start_time: 0,
    name: 'Музыка — ночь', character_id: null, color: '#B07AE0', muted: false, solo: false,
    clips: [clip('c11', 't-music', 'Ночь в усадьбе.mp3', 0, 330, '#B07AE0', 0.32)],
  },
  {
    id: 't-sfx', project_id: 'cherry', type: 'sfx', audio_path: 'sfx/wind.wav', volume: 0.25, pan: -0.2, start_time: 0,
    name: 'SFX — ветер', character_id: null, color: '#D4A017', muted: false, solo: false,
    clips: [clip('c12', 't-sfx', 'Ветер_дальний.wav', 0, 330, '#D4A017', 0.25)],
  },
  {
    id: 't-atm', project_id: 'cherry', type: 'atmosphere', audio_path: 'atm/night.wav', volume: 0.2, pan: 0, start_time: 0,
    name: 'Атмосфера', character_id: null, color: '#3AA8A0', muted: false, solo: false,
    clips: [clip('c13', 't-atm', 'Атмосфера_ночь.wav', 0, 330, '#3AA8A0', 0.2)],
  },
  {
    id: 't-master', project_id: 'cherry', type: 'master', audio_path: null, volume: 0.7, pan: 0, start_time: 0,
    name: 'Мастер', character_id: null, color: '#C4B5FD', muted: false, solo: false,
    clips: [clip('c14', 't-master', 'Мастер', 0, 330, '#C4B5FD', 0.7)],
  },
];

// Selected clip in the mockup is Диалог 02 of Ranevskaya: start 01:20, duration 01:15 — I'll set those exactly
tracks[0].clips[1].start_time = 80;
tracks[0].clips[1].duration = 75;
tracks[0].clips[1].volume = dbToApprox(-4.5);
tracks[0].clips[1].pan = 0;
tracks[0].clips[1].fade_in_ms = 300;
tracks[0].clips[1].fade_out_ms = 400;
tracks[0].clips[1].eq_low = 2.0;
tracks[0].clips[1].eq_mid = -1.0;
tracks[0].clips[1].eq_high = 1.5;

function dbToApprox(db: number) {
  return Math.pow(10, db / 20);
}

const mix: Mix = {
  id: 'mix-cherry',
  project_id: 'cherry',
  master_volume: 0.7,
  sample_rate: 24000,
  crossfade_ms: 40,
  snap: 'beat',
  zoom: 100,
};

export const CHERRY: ProjectDetail = {
  project: PROJECTS[0],
  acts,
  scenes,
  characters,
  lines,
  tracks,
  mix,
};

function stubDetail(project: Project): ProjectDetail {
  return {
    project,
    acts: [],
    scenes: [],
    characters: [],
    lines: [],
    tracks: [],
    mix: { id: `mix-${project.id}`, project_id: project.id, master_volume: 0.7, sample_rate: 24000, crossfade_ms: 40, snap: 'beat', zoom: 100 },
  };
}

export const PROJECT_DETAILS: Record<string, ProjectDetail> = {
  cherry: CHERRY,
  hamlet: stubDetail(PROJECTS[1]),
  seagull: stubDetail(PROJECTS[2]),
};

export const VOICES: Voice[] = [
  { id: 'v-warm-f', name: 'Женский тёплый', kind: 'preset', gender: 'female', style_tags: ['женский', 'спокойный', 'тёплый'], wave_seed: 11 },
  { id: 'v-baritone', name: 'Мужской баритон', kind: 'preset', gender: 'male', style_tags: ['мужской', 'баритон', 'спокойный'], wave_seed: 22 },
  { id: 'v-elder', name: 'Старческий', kind: 'preset', gender: 'male', style_tags: ['мужской', 'старческий', 'спокойный'], wave_seed: 33 },
  { id: 'v-child', name: 'Детский', kind: 'preset', gender: 'child', style_tags: ['детский', 'высокий', 'живой'], wave_seed: 44 },
  { id: 'cv-01', name: 'CustomVoice-01', kind: 'cloned', gender: 'female', style_tags: ['женский', 'нейтральный', 'клонированный'], wave_seed: 51 },
  { id: 'cv-02', name: 'CustomVoice-02', kind: 'cloned', gender: 'male', style_tags: ['мужской', 'драматичный', 'клонированный'], wave_seed: 52 },
  { id: 'cv-03', name: 'CustomVoice-03', kind: 'cloned', gender: 'female', style_tags: ['женский', 'спокойный', 'клонированный'], wave_seed: 53 },
];

export const JOBS: GenerationJob[] = [
  { id: '7821', project_id: 'cherry', project_name: 'Вишнёвый сад (Акт 2)', scope: 'scene', scope_label: 'Сцена', character_id: 'ranevskaya', character_name: 'Раневская', progress: 62, status: 'generating', eta: '00:01:48', took: null, error: null },
  { id: '7820', project_id: 'cherry', project_name: 'Вишнёвый сад (Акт 2)', scope: 'line', scope_label: 'Реплика', character_id: 'lopakhin', character_name: 'Лопахин', progress: 0, status: 'queued', eta: null, took: null, error: null },
  { id: '7819', project_id: 'hamlet', project_name: 'Гамлет', scope: 'character', scope_label: 'Персонаж', character_id: 'hamlet', character_name: 'Гамлет', progress: 0, status: 'queued', eta: null, took: null, error: null },
  { id: '7818', project_id: 'seagull', project_name: 'Ревизор', scope: 'play', scope_label: 'Вся пьеса', character_id: null, character_name: null, progress: 0, status: 'queued', eta: null, took: null, error: null },
  { id: '7817', project_id: 'gorky', project_name: 'На дне', scope: 'scene', scope_label: 'Сцена', character_id: 'luka', character_name: 'Лука', progress: 100, status: 'done', eta: null, took: '00:02:15', error: null },
  { id: '7816', project_id: 'crime', project_name: 'Преступление и наказание', scope: 'line', scope_label: 'Реплика', character_id: 'raskolnikov', character_name: 'Раскольников', progress: 100, status: 'done', eta: null, took: '00:01:03', error: null },
  { id: '7815', project_id: 'cherry', project_name: 'Вишнёвый сад (Акт 1)', scope: 'scene', scope_label: 'Сцена', character_id: 'dunyasha', character_name: 'Дуняша', progress: 0, status: 'error', eta: null, took: null, error: 'Connection timeout to TTS service after 30s\nTraceback (most recent call last):\n  File "tts_pipeline.py", line 342, in run\n    result = self._generate_audio(**payload)' },
  { id: '7814', project_id: 'hamlet', project_name: 'Гамлет', scope: 'character', scope_label: 'Персонаж', character_id: 'ophelia', character_name: 'Офелия', progress: 0, status: 'cancelled', eta: null, took: null, error: null },
];

export const QUEUE_LOGS: QueueLogEntry[] = [
  { time: '12:45:10', level: 'INFO', message: 'Задача #7821 (Вишнёвый сад / Сцена 2) — начало генерации (worker 1)' },
  { time: '12:45:08', level: 'INFO', message: 'Задача #7820 (Вишнёвый сад / Реплика 45) — поставлена в очередь' },
  { time: '12:45:05', level: 'WARN', message: 'Низкий запас VRAM: 9.2/12 ГБ (76.7%)' },
  { time: '12:44:59', level: 'ERROR', message: 'Задача #7815 (Вишнёвый сад / Сцена 1) — ошибка генерации: Connection timeout' },
  { time: '12:44:51', level: 'INFO', message: 'Задача #7815 — перемещена в ошибочные' },
];

export const XAI_SETTINGS: XaiSettings = {
  key_configured: true,
  key_preview: '••••••••••••••••',
  module_enabled: true,
  daily_budget_usd: 5,
  project_budget_usd: 5,
  confirm_threshold_tokens: 8000,
  confirm_threshold_usd: 0.05,
  system_prompt_style: 'balanced',
  skip_confirm_below_tokens: 0,
};

export const XAI_LOGS: XAIRequestLog[] = [
  { id: 'x1', project_id: 'cherry', timestamp: '2025-05-21T14:32:18Z', mode: 'full', prompt_tokens: 6214, completion_tokens: 1128, estimated_cost: 0.04, actual_cost: 0.0421, status: 'success' },
  { id: 'x2', project_id: 'cherry', timestamp: '2025-05-21T13:47:05Z', mode: 'stress', prompt_tokens: 2341, completion_tokens: 512, estimated_cost: 0.015, actual_cost: 0.0157, status: 'success' },
  { id: 'x3', project_id: 'cherry', timestamp: '2025-05-21T11:09:42Z', mode: 'format-only', prompt_tokens: 4102, completion_tokens: 832, estimated_cost: 0.025, actual_cost: 0.0263, status: 'success' },
  { id: 'x4', project_id: 'hamlet', timestamp: '2025-05-21T09:22:11Z', mode: 'emotion', prompt_tokens: 3876, completion_tokens: 1024, estimated_cost: 0.027, actual_cost: 0.0289, status: 'partial' },
  { id: 'x5', project_id: 'cherry', timestamp: '2025-05-20T18:55:33Z', mode: 'full', prompt_tokens: 7953, completion_tokens: 1501, estimated_cost: 0.05, actual_cost: 0.0552, status: 'error' },
];

export const DAILY_SPEND = [
  { day: '15 мая', usd: 2.31 },
  { day: '16 мая', usd: 3.42 },
  { day: '17 мая', usd: 4.18 },
  { day: '18 мая', usd: 2.97 },
  { day: '19 мая', usd: 4.86 },
  { day: '20 мая', usd: 3.21 },
  { day: '21 мая', usd: 4.05 },
];

export const MODE_SHARE = [
  { mode: 'format-only', label: 'Форматирование', pct: 38.7, color: '#5B9FFF' },
  { mode: 'stress', label: 'Ударения', pct: 24.5, color: '#A78BFA' },
  { mode: 'emotion', label: 'Эмоции', pct: 18.9, color: '#E879A9' },
  { mode: 'full', label: 'Полная', pct: 17.9, color: '#4ECD8A' },
];

export const MONTH_SPEND_POINTS = [2.1, 2.4, 2.2, 2.8, 3.1, 2.9, 3.4, 3.0, 3.6, 3.3, 3.8, 3.5, 4.0, 3.7, 4.2, 3.9, 4.4, 4.1, 4.6, 4.3, 4.8];

export const DIFF_CHANGES: DiffChange[] = [
  { line_no: 1, original: 'Раневская: Пришёл... Наконец-то ты пришёл.', marked: 'Раневская: [устало, сквозь слёзы] Пришёл... <break:800ms> Наконец-то ты пришёл.', accepted: true, summary: '[устало, сквозь слёзы]…', summary_kind: 'add' },
  { line_no: 2, original: 'Я так долго ждала тебя.', marked: 'Я так долго ждала тебя. <break:500ms>', accepted: true, summary: '<break:500ms>', summary_kind: 'add' },
  { line_no: 3, original: 'Каждый день... Каждый час...', marked: '[устало] Каждый день... <break:400ms> Каждый час...', accepted: false, summary: '[устало]…', summary_kind: 'add' },
  { line_no: 4, original: 'Думала, что уже не придешь.', marked: 'Думала, что уже не придешь.', accepted: false, summary: 'не → не', summary_kind: 'replace' },
  { line_no: 5, original: 'А ты здесь... Как же я соскучилась.', marked: 'А ты здесь... <break:600ms> Как же я соскучилась.', accepted: false, summary: '<break:600ms>', summary_kind: 'add' },
  { line_no: 6, original: 'Подойди ближе.', marked: '[нежно] Подойди ближе. <break:300ms>', accepted: true, summary: '[нежно]…', summary_kind: 'add' },
  { line_no: 7, original: 'Дай мне руку.', marked: 'Дай мне руку. <break:400ms>', accepted: false, summary: '<break:400ms>', summary_kind: 'add' },
  { line_no: 8, original: 'Теперь уже всё будет хорошо.', marked: '[уверенно, с надеждой] Теперь уже всё будет хорошо.', accepted: false, summary: '[уверенно, с надеждой]…', summary_kind: 'add' },
  { line_no: 9, original: 'Я так устала без тебя...', marked: 'Я так устала без тебя... <break:700ms>', accepted: false, summary: '<break:700ms>', summary_kind: 'add' },
  { line_no: 10, original: 'Но теперь ты со мной.', marked: '[тепло] Но теперь ты со мной.', accepted: true, summary: '[тепло]…', summary_kind: 'add' },
];

export const SESSION_SPENT_USD = 0.07;
