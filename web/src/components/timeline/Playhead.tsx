export default function Playhead({ left }: { left: number }) {
  return <div className="playhead" data-testid="playhead" style={{ left }} />;
}

export function SnapGuide({ left }: { left: number }) {
  return <div className="snap-guide" data-testid="snap-guide" style={{ left }} />;
}
