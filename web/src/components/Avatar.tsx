import { useRef, type ChangeEvent } from 'react';

export type AvatarSize = 'sm' | 'md' | 'lg';

export function Avatar({
  src,
  name,
  size = 'md',
  color,
  testId,
  className,
}: {
  src?: string | null;
  name?: string;
  size?: AvatarSize;
  color?: string;
  testId?: string;
  className?: string;
}) {
  const sizeCls = size === 'sm' ? 'avatar-sm' : size === 'lg' ? 'avatar-lg' : 'avatar';
  const cls = [sizeCls, src ? 'avatar-img' : '', className || ''].filter(Boolean).join(' ');
  const letter = (name || '?').trim().slice(0, 1).toUpperCase() || '?';
  if (src) {
    return <img className={cls} src={src} alt={name || ''} data-testid={testId} />;
  }
  return (
    <span className={cls} style={color ? { background: color } : undefined} data-testid={testId} aria-hidden>
      {letter}
    </span>
  );
}

const ACCEPT = 'image/png,image/jpeg,image/webp,.png,.jpg,.jpeg,.webp';

/** Upload / replace / delete a square avatar (server crops). */
export function AvatarEditor({
  src,
  name,
  color,
  onUpload,
  onDelete,
  testId = 'avatar-editor',
  hint,
}: {
  src?: string | null;
  name?: string;
  color?: string;
  onUpload: (file: File) => void;
  onDelete?: () => void;
  testId?: string;
  hint?: string;
}) {
  const input = useRef<HTMLInputElement>(null);
  function onChange(e: ChangeEvent<HTMLInputElement>) {
    const f = e.target.files?.[0];
    e.target.value = '';
    if (f) onUpload(f);
  }
  return (
    <div className="avatar-editor" data-testid={testId}>
      <Avatar src={src} name={name} size="lg" color={color} testId={`${testId}-img`} />
      <div className="avatar-editor-actions">
        <label className="btn ghost sm">
          {src ? 'Заменить фото' : 'Загрузить фото'}
          <input ref={input} type="file" accept={ACCEPT} hidden onChange={onChange} data-testid={`${testId}-file`} />
        </label>
        {src && onDelete ? (
          <button type="button" className="btn ghost sm" onClick={onDelete} data-testid={`${testId}-delete`}>
            Убрать
          </button>
        ) : null}
        {hint ? <div className="muted" style={{ fontSize: 11 }}>{hint}</div> : null}
      </div>
    </div>
  );
}
