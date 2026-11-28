import { Component, type ErrorInfo, type ReactNode } from 'react';

type Props = { children: ReactNode };
type State = { error: Error | null };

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
      return (
        <div className="page" data-testid="timeline-error" role="alert">
          <h1>Таймлайн остановился</h1>
          <p>Ошибка воспроизведения не должна ронять всю страницу. Можно попробовать снова.</p>
          <pre className="muted" data-testid="timeline-error-message">{this.state.error.message}</pre>
          <button type="button" className="btn primary" data-testid="timeline-error-retry" onClick={this.retry}>
            Попробовать снова
          </button>
        </div>
      );
    }
    return this.props.children;
  }
}
