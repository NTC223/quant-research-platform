import { fireEvent, render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { MAC_DINH_SETTINGS, SettingsModal } from './settings-modal';

describe('SettingsModal', () => {
  it('có đủ hai nút Apply và Save as Default', () => {
    render(<SettingsModal open settings={MAC_DINH_SETTINGS} onApply={vi.fn()} onClose={vi.fn()} />);
    expect(screen.getByRole('button', { name: 'Apply' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Save as Default' })).toBeInTheDocument();
  });

  it('NEUTRALIZATION đúng 4 giá trị validator nhận, KHÔNG có subindustry', () => {
    render(<SettingsModal open settings={MAC_DINH_SETTINGS} onApply={vi.fn()} onClose={vi.fn()} />);
    fireEvent.click(screen.getByTestId('setting-neutralization'));
    const items = screen.getAllByRole('option').map((el) => el.textContent);
    expect(items).toEqual(['None', 'Market', 'Sector', 'Industry']);
    expect(items).not.toContain('Subindustry');
  });

  it('UNIVERSE đúng sáu rổ theo thứ tự UNIVERSE_OPTIONS', () => {
    render(<SettingsModal open settings={MAC_DINH_SETTINGS} onApply={vi.fn()} onClose={vi.fn()} />);
    fireEvent.click(screen.getByTestId('setting-universe'));
    const items = screen.getAllByRole('option').map((el) => el.textContent);
    expect(items).toEqual(['TOP3000', 'TOP2000', 'TOP1000', 'TOP500', 'TOP200', 'TOPSP500']);
  });

  it('MONTHS khoá lại vì engine chỉ chia theo năm', () => {
    render(<SettingsModal open settings={MAC_DINH_SETTINGS} onApply={vi.fn()} onClose={vi.fn()} />);
    expect(screen.getByTestId('setting-test-period-months')).toBeDisabled();
  });

  it('không có ô BOOK SIZE -- WorldQuant không có, và mặc định 20 triệu là đúng', () => {
    render(<SettingsModal open settings={MAC_DINH_SETTINGS} onApply={vi.fn()} onClose={vi.fn()} />);
    expect(screen.queryByTestId('setting-book-size')).not.toBeInTheDocument();
  });

  it('năm ô một-giá-trị là <button> mở popup, đúng DOM thật (không phải <select>)', () => {
    render(<SettingsModal open settings={MAC_DINH_SETTINGS} onApply={vi.fn()} onClose={vi.fn()} />);
    const mong = {
      'setting-language': 'Fast Expression',
      'setting-instrument-type': 'Equity',
      'setting-region': 'USA',
      'setting-delay': '1',
      'setting-unit-handling': 'Verify',
    };
    for (const [id, giaTri] of Object.entries(mong)) {
      const btn = screen.getByTestId(id);
      expect(btn.tagName).toBe('BUTTON');
      expect(btn).toHaveTextContent(giaTri);
      expect(btn).toHaveClass('code-editor-settings__form-element-dropdown', 'dropdown-custom');
    }
  });

  it('bấm dropdown Universe thì mở popup, chọn TOP1000 thì đổi giá trị', () => {
    render(<SettingsModal open settings={MAC_DINH_SETTINGS} onApply={vi.fn()} onClose={vi.fn()} />);
    const trigger = screen.getByTestId('setting-universe');
    expect(trigger.tagName).toBe('BUTTON');
    fireEvent.click(trigger);
    fireEvent.click(screen.getByText('TOP1000'));
    expect(screen.getByTestId('setting-universe')).toHaveTextContent('TOP1000');
  });

  it('docSettingsDaLuu chịu được localStorage ném lỗi', async () => {
    const { docSettingsDaLuu } = await import('./settings-modal');
    const goc = Object.getOwnPropertyDescriptor(window, 'localStorage');
    Object.defineProperty(window, 'localStorage', {
      configurable: true,
      get() { throw new Error('bị chặn'); },
    });
    expect(docSettingsDaLuu()).toEqual(MAC_DINH_SETTINGS);
    if (goc) Object.defineProperty(window, 'localStorage', goc);
  });

  it('gõ được 0.08 vào ô truncation và onApply trả ra đúng 0.08', () => {
    const onApply = vi.fn();
    render(<SettingsModal open settings={MAC_DINH_SETTINGS} onApply={onApply} onClose={vi.fn()} />);

    const truncationInput = screen.getByTestId('setting-truncation') as HTMLInputElement;
    fireEvent.change(truncationInput, { target: { value: '0.08' } });
    expect(truncationInput.value).toBe('0.08');

    fireEvent.click(screen.getByRole('button', { name: 'Apply' }));
    expect(onApply).toHaveBeenCalledOnce();
    expect(onApply).toHaveBeenCalledWith(
      expect.objectContaining({
        truncation: 0.08,
      }),
    );
  });
});
