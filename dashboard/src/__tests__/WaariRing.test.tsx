/**
 * @jest-environment jsdom
 *
 * WaariRing anomaly rendering — Stage C's learned-baseline signals
 * ("learned:"-prefixed anomaly strings) get their own sky/Brain section so
 * owners can tell "Waari learned this device doesn't behave like itself"
 * apart from hard rule trips (amber/AlertTriangle). These tests pin the
 * split, the prefix stripping, and the display cap.
 */
import { describe, it, expect, jest } from '@jest/globals';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom/jest-globals';

jest.mock('lucide-react', () => ({
  AlertTriangle: () => null,
  Brain: () => null,
}));

import { WaariRing } from '@/components/waari/WaariRing';

function renderRing(anomalies: string[]) {
  return render(<WaariRing score={40} threatLevel="ELEVATED" anomalies={anomalies} />);
}

describe('WaariRing anomaly rendering', () => {
  it('splits rule and learned anomalies into their own sections', () => {
    renderRing(['SIM card changed', 'learned: rarely active at 03:00']);
    expect(screen.getByText('Anomalies Detected')).toBeInTheDocument();
    expect(screen.getByText('Learned Signals')).toBeInTheDocument();
    expect(screen.getByText('SIM card changed')).toBeInTheDocument();
    expect(screen.getByText('rarely active at 03:00')).toBeInTheDocument();
  });

  it('strips the learned: prefix from the displayed text', () => {
    renderRing(['learned: none of this phone\u2019s usual Wi-Fi nearby']);
    expect(screen.queryByText(/^learned:/)).not.toBeInTheDocument();
    expect(screen.getByText('none of this phone\u2019s usual Wi-Fi nearby')).toBeInTheDocument();
  });

  it('renders only the learned section when every anomaly is learned', () => {
    renderRing([
      'learned: rarely active at 03:00',
      'learned: far outside this phone\u2019s usual places',
    ]);
    expect(screen.queryByText('Anomalies Detected')).not.toBeInTheDocument();
    expect(screen.getByText('Learned Signals')).toBeInTheDocument();
  });

  it('renders only the rule section when no anomaly is learned', () => {
    renderRing(['Airplane mode activated']);
    expect(screen.getByText('Anomalies Detected')).toBeInTheDocument();
    expect(screen.queryByText('Learned Signals')).not.toBeInTheDocument();
  });

  it('renders nothing when the anomaly list is empty', () => {
    const { container } = renderRing([]);
    expect(screen.queryByText('Anomalies Detected')).not.toBeInTheDocument();
    expect(screen.queryByText('Learned Signals')).not.toBeInTheDocument();
    expect(container).toBeInTheDocument();
  });

  it('keeps the 5-row display cap across both sections', () => {
    renderRing([
      'Rule A',
      'Rule B',
      'Rule C',
      'Rule D',
      'Rule E',
      'learned: the sixth signal — rule rows take the budget',
    ]);
    expect(screen.getByText('Rule A')).toBeInTheDocument();
    expect(screen.getByText('Rule E')).toBeInTheDocument();
    expect(screen.queryByText('Learned Signals')).not.toBeInTheDocument();
    expect(
      screen.queryByText('the sixth signal — rule rows take the budget'),
    ).not.toBeInTheDocument();
  });
});
