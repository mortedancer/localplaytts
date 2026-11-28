import { render, screen, fireEvent } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import TimelineErrorBoundary from './TimelineErrorBoundary';

function Boom(): JSX.Element {
  throw new Error('boom from timeline');
}

function Ok() {
  return <div data-testid="timeline-ok">ok</div>;
}

describe('TimelineErrorBoundary', () => {
  it('shows a recoverable panel instead of bubbling, and retry remounts children', () => {
    const spy = vi.spyOn(console, 'error').mockImplementation(() => {});
    let shouldThrow = true;
    function MaybeBoom() {
      if (shouldThrow) return <Boom />;
      return <Ok />;
    }
    render(
      <TimelineErrorBoundary>
        <MaybeBoom />
      </TimelineErrorBoundary>,
    );
    expect(screen.getByTestId('timeline-error')).toBeInTheDocument();
    expect(screen.getByRole('heading')).toHaveTextContent('The timeline stopped');
    expect(screen.getByTestId('timeline-error-retry')).toHaveTextContent('Try again');
    expect(screen.getByTestId('timeline-error-message')).toHaveTextContent('boom from timeline');
    shouldThrow = false;
    fireEvent.click(screen.getByTestId('timeline-error-retry'));
    expect(screen.getByTestId('timeline-ok')).toBeInTheDocument();
    expect(screen.queryByTestId('timeline-error')).toBeNull();
    spy.mockRestore();
  });
});
