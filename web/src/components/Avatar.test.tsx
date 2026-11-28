import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import { Avatar, AvatarEditor } from './Avatar';

describe('Avatar', () => {
  it('shows the initial when there is no image', () => {
    render(<Avatar name="Анна" testId="a" />);
    const el = screen.getByTestId('a');
    expect(el.tagName).toBe('SPAN');
    expect(el).toHaveTextContent('А');
  });

  it('renders an img when a src is given', () => {
    render(<Avatar name="Анна" src="/api/v1/x/avatar" testId="a" />);
    const el = screen.getByTestId('a');
    expect(el.tagName).toBe('IMG');
    expect(el).toHaveAttribute('src', '/api/v1/x/avatar');
    expect(el).toHaveAttribute('alt', 'Анна');
  });
});

describe('AvatarEditor', () => {
  it('uploads a file and can delete when a photo is already set', () => {
    const onUpload = vi.fn();
    const onDelete = vi.fn();
    render(<AvatarEditor src="/a.webp" name="Кира" onUpload={onUpload} onDelete={onDelete} testId="ed" />);
    expect(screen.getByTestId('ed-img').tagName).toBe('IMG');
    const file = new File([new Uint8Array([1, 2, 3])], 'kira.png', { type: 'image/png' });
    fireEvent.change(screen.getByTestId('ed-file'), { target: { files: [file] } });
    expect(onUpload).toHaveBeenCalledTimes(1);
    expect(onUpload.mock.calls[0][0]).toBe(file);
    fireEvent.click(screen.getByTestId('ed-delete'));
    expect(onDelete).toHaveBeenCalledTimes(1);
  });

  it('hides delete when there is no photo', () => {
    render(<AvatarEditor name="Кира" onUpload={() => undefined} onDelete={() => undefined} testId="ed" />);
    expect(screen.getByTestId('ed-img').tagName).toBe('SPAN');
    expect(screen.queryByTestId('ed-delete')).toBeNull();
  });
});
