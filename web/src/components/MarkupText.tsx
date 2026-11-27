import { tokenizeMarkup, tokenClassName } from '@/lib/markup';

export default function MarkupText({ text, className }: { text: string; className?: string }) {
  const tokens = tokenizeMarkup(text);
  return (
    <span className={className}>
      {tokens.map((t, i) =>
        t.kind === 'text' ? (
          <span key={i}>{t.raw}</span>
        ) : (
          <span key={i} className={tokenClassName(t.kind)}>
            {t.raw}
          </span>
        ),
      )}
    </span>
  );
}
