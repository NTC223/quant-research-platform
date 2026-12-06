import { fireEvent, render, screen } from '@testing-library/react';
import React from 'react';
import { describe, expect, it, vi } from 'vitest';

import { AlphaFilterBuilder } from './alpha-filter-builder';
import { FIELD_DEFS } from './alpha-filter-model';

describe('AlphaFilterBuilder: panel của nút Filter', () => {
  it('chỉ liệt kê field có dữ liệu thật ở backend', () => {
    render(<AlphaFilterBuilder open />);
    fireEvent.click(screen.getByText('Select filter type'));
    for (const label of ['Sharpe', 'Returns (%)', 'Turnover (%)', 'Universe', 'Date Created (EST)']) {
      expect(screen.getByText(label)).toBeInTheDocument();
    }
    expect(screen.queryByText('Tag')).not.toBeInTheDocument();
    expect(screen.queryByText('Self-Correlation')).not.toBeInTheDocument();
    expect(FIELD_DEFS.length).toBeGreaterThan(15);
  });

  it('toán tử bị khoá tới khi chọn field; chọn field thì mở toán tử đúng kiểu', () => {
    render(<AlphaFilterBuilder open />);
    expect(screen.getByText('Select an operator').closest('.ui')).toHaveClass('disabled');
    fireEvent.click(screen.getByText('Select filter type'));
    fireEvent.click(screen.getByText('Sharpe'));
    expect(screen.getByText('Select an operator').closest('.ui')).not.toHaveClass('disabled');
    fireEvent.click(screen.getByText('Select an operator'));
    expect(screen.getByText('greater than')).toBeInTheDocument();
    expect(screen.getByText('between')).toBeInTheDocument();
    expect(screen.queryByText('contains')).not.toBeInTheDocument();
  });

  it('Add filter chỉ bật khi đủ field + toán tử + giá trị, rồi gọi onAdd với điều kiện', () => {
    const onAdd = vi.fn();
    render(<AlphaFilterBuilder open onAdd={onAdd} />);
    const add = screen.getByRole('button', { name: 'Add filter' });
    expect(add).toBeDisabled();

    fireEvent.click(screen.getByText('Select filter type'));
    fireEvent.click(screen.getByText('Sharpe'));
    fireEvent.click(screen.getByText('Select an operator'));
    fireEvent.click(screen.getByText('greater than'));
    expect(add).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Filter value'), { target: { value: '1.5' } });
    expect(add).toBeEnabled();
    fireEvent.click(add);
    expect(onAdd).toHaveBeenCalledWith({ field: 'sharpe', op: 'gt', value: 1.5 });
  });

  it('between cần hai giá trị; Reset đưa panel về ban đầu và báo onReset', () => {
    const onAdd = vi.fn();
    const onReset = vi.fn();
    render(<AlphaFilterBuilder open onAdd={onAdd} onReset={onReset} />);
    fireEvent.click(screen.getByText('Select filter type'));
    fireEvent.click(screen.getByText('Turnover (%)'));
    fireEvent.click(screen.getByText('Select an operator'));
    fireEvent.click(screen.getByText('between'));
    fireEvent.change(screen.getByLabelText('Filter value'), { target: { value: '10' } });
    expect(screen.getByRole('button', { name: 'Add filter' })).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Filter value to'), { target: { value: '30' } });
    fireEvent.click(screen.getByRole('button', { name: 'Add filter' }));
    expect(onAdd).toHaveBeenCalledWith({ field: 'turnover', op: 'between', value: [10, 30] });

    fireEvent.click(screen.getByRole('button', { name: 'Reset' }));
    expect(onReset).toHaveBeenCalled();
    expect(screen.getByText('Select filter type')).toBeInTheDocument();
  });

  it('field dạng chọn (Universe) lấy giá trị từ options và gửi danh sách', () => {
    const onAdd = vi.fn();
    render(<AlphaFilterBuilder open onAdd={onAdd} options={{ universe: ['TOP1000', 'TOP3000'] }} />);
    fireEvent.click(screen.getByText('Select filter type'));
    fireEvent.click(screen.getByText('Universe'));
    fireEvent.click(screen.getByText('Select an operator'));
    fireEvent.click(screen.getByText('is any of'));
    fireEvent.click(document.getElementById('filter-value') as HTMLElement);
    fireEvent.click(screen.getByLabelText('TOP1000'));
    fireEvent.click(screen.getByLabelText('TOP3000'));
    fireEvent.click(screen.getByRole('button', { name: 'Apply' }));
    fireEvent.click(screen.getByRole('button', { name: 'Add filter' }));
    expect(onAdd).toHaveBeenCalledWith({ field: 'universe', op: 'in', value: ['TOP1000', 'TOP3000'] });
  });

});
