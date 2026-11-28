import { Component, type ErrorInfo, type ReactNode } from 'react';
import { t as tu } from '@/i18n';

type Props = { children: ReactNode };
type State = { error: Error | null };

function TimelineErrorPanel({ error, onRetry }: { error: Error; onRetry: () => void }) {
  return (
    <div className="page" data-testid="timeline-error" role="alert">
      <h1>{tu('timeline.error_title')}</h1>
      <p>{tu('timeline.error_body')}</p>
      <pre className="muted" data-testid="timeline-error-message">{error.message}</pre>
      <button type="button" className="btn primary" data-testid="timeline-error-retry" onClick={onRetry}>
        {tu('timeline.error_retry')}
      </button>
    </div>
  );
}

/**
 * Isolates a timeline crash (for example React #185 / maximum update depth)
 * so the rest of the app stays usable and the user can retry.
 */
export default class TimelineErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('Timeline crashed', error, info.componentStack);
  }

  private retry = () => {
    this.setState({ error: null });
  };

  render() {
    if (this.state.error) {
      return <TimelineErrorPanel error={this.state.error} onRetry={this.retry} />;
    }
    return this.props.children;
  }
}
