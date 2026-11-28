import { useEffect, useRef } from 'react';
import { lineAudioUrl } from '@/api/audio';
import { useClipPlayer } from '@/audio/useClipPlayer';
import Waveform from '@/components/Waveform';
import { IPause, IPlay, IDownload } from '@/components/Icons';
import { formatClock } from '@/lib/format';
import { t as tu } from '@/i18n';

/** Mini-player on the stream-01 useClipPlayer (HTMLAudioElement, one player at a time).
 *  Play is disabled with a title only while metadata is loading or the file is missing.
 */
export default function LineMiniPlayer({
  src,
  durationSec,
  seed = 1,
  color = '#a78bfa',
  height = 28,
  showDownload = false,
  testId,
  playRequest = null,
  onPlayRequestHandled,
  onPlayingChange,
}: {
  src: string | null;
  durationSec?: number | null;
  seed?: number;
  color?: string;
  height?: number;
  showDownload?: boolean;
  testId?: string;
  /** pc-run-fixes #7: a pending request from the editor row ▶ — start (or, if already
   *  playing, pause) this player, then onPlayRequestHandled() so the parent clears it.
   *  The row ▶ plays through this mini-player, so its time tracks the playing line. */
  playRequest?: number | null;
  onPlayRequestHandled?: () => void;
  onPlayingChange?: (playing: boolean) => void;
}) {
  const player = useClipPlayer(src);
  useEffect(() => {
    if (!playRequest) return;
    if (src) player.toggle();
    onPlayRequestHandled?.();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playRequest, src]);
  const playingCb = useRef(onPlayingChange);
  playingCb.current = onPlayingChange;
  useEffect(() => {
    playingCb.current?.(player.playing);
  }, [player.playing]);
  const hookLive = Boolean(src) && (player.duration > 0 || player.playing);
  const duration = player.duration > 0 ? player.duration : durationSec ?? 0;
  const position = hookLive ? player.position : 0;
  const progress = duration > 0 ? Math.min(1, position / duration) : -1;
  const title = !src
    ? tu('s.a702e4b28d')
    : hookLive
      ? (player.playing ? tu('s.03498e395a') : tu('s.6aa61e4f0a'))
      : tu('s.231d843d30');

  return (
    <div className="prod-mini-player" data-testid={testId}>
      <Waveform seed={seed} color={color} height={height} progress={progress} />
      <div className="row">
        <button
          type="button"
          className={'play-mini' + (player.playing ? ' on' : '')}
          disabled={!hookLive}
          title={title}
          aria-label={title}
          data-testid={testId ? `${testId}-play` : undefined}
          onClick={(e) => {
            e.stopPropagation();
            if (hookLive) player.toggle();
          }}
        >
          {player.playing ? <IPause size={11} /> : <IPlay size={11} />}
        </button>
        <span className="muted" data-testid={testId ? `${testId}-time` : undefined}>
          {formatClock(position, 2)} / {duration ? formatClock(duration, 2) : '—'}
        </span>
        {showDownload && src && (
          <a
            className="icon-btn"
            href={src}
            download
            title={tu('s.fe8f79f29d')}
            aria-label={tu('s.fe8f79f29d')}
            data-testid={testId ? `${testId}-download` : undefined}
            onClick={(e) => e.stopPropagation()}
            style={{ marginLeft: 'auto' }}
          >
            <IDownload size={14} />
          </a>
        )}
      </div>
    </div>
  );
}

export function linePlayerSrc(
  projectId: string,
  line: { id: string; audio_path?: string | null; updated_at?: string | null },
): string | null {
  if (!line.audio_path) return null;
  return lineAudioUrl(projectId, line.id, line.updated_at ?? undefined);
}
