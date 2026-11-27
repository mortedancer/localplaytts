import { describe, expect, it } from 'vitest';
import { render, screen } from '@testing-library/react';
import { EngineSideFooter } from './Chrome';
import type { SystemStatus } from '@/types/models';

const base: SystemStatus = {
  offline: false, gpu_name: 'RTX', vram_used_gb: 1, vram_total_gb: 2, temperature_c: null,
  engine_version: '1', engine_status: 'qwen', workers_active: 0, disk_free_gb: 0, disk_total_gb: 0, backend: 'qwen',
};

describe('EngineSideFooter garble ASR warning (pc-run-fixes-3 #3)', () => {
  it('shows the warning with the full text in the title', () => {
    render(<EngineSideFooter status={{ ...base, garble_warning: 'Детектор каши: в окружении приложения нет faster_whisper' }} />);
    const w = screen.getByTestId('engine-garble-warning');
    expect(w.textContent).toContain('только эвристики');
    expect(w.getAttribute('title')).toContain('нет faster_whisper');
  });
  it('shows nothing extra without a warning', () => {
    render(<EngineSideFooter status={base} />);
    expect(screen.queryByTestId('engine-garble-warning')).toBeNull();
  });
});
