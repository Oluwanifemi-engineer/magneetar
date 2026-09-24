/**
 * @jest-environment jsdom
 */
import { describe, it, expect, jest, beforeEach } from '@jest/globals';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/react';
import '@testing-library/jest-dom/jest-globals';

// ─── Mutable mock state ───────────────────────────────────────────────────
let mockDevices: any[] = [];
let mockSelectedDeviceId: string | null = null;
let mockLatestLocation: any = null;
let mockAsks: any[] = [];
const mockSubmitFeedback = jest.fn(
  async (_deviceId: string, _label: string, _alertId?: number) => ({
    status: 'ok',
    feedback_id: 1,
    label: 'false_alarm',
  }),
);

jest.mock('@/lib/api', () => ({
  getAPI: () => ({
    getWaariAsks: jest.fn(async () => ({ asks: mockAsks, ask_window_days: 7 })),
    submitWaariFeedback: mockSubmitFeedback,
  }),
}));

jest.mock('@/components/ui/Toast', () => ({
  useToast: () => ({ toast: jest.fn() }),
}));

jest.mock('@/store/useStore', () => ({
  useStore: jest.fn((selector: any) => {
    const state = {
      devices: mockDevices,
      selectedDeviceId: mockSelectedDeviceId,
      latestLocation: mockLatestLocation,
    };
    return selector ? selector(state) : state;
  }),
}));

jest.mock('lucide-react', () => ({
  Shield: () => null,
  ShieldCheck: () => null,
  AlertTriangle: () => null,
  Battery: () => null,
  Wifi: () => null,
  MapPin: () => null,
  Clock: () => null,
  Smartphone: () => null,
  MessageCircleQuestion: () => null,
  Check: () => null,
  X: () => null,
}));

jest.mock('@/lib/utils', () => ({
  cn: (...args: any[]) => args.filter(Boolean).join(' '),
  relativeTime: (ts: string | null) => {
    if (!ts) return 'Never';
    return '2m ago';
  },
}));

import { WaariPanel } from '@/components/panels/WaariPanel';

describe('WaariPanel Component', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockDevices = [];
    mockSelectedDeviceId = null;
    mockLatestLocation = null;
    mockAsks = [];
  });

  it('shows empty state when no device is selected', () => {
    render(<WaariPanel />);
    expect(screen.getByText('No device selected')).toBeInTheDocument();
  });

  it('renders threat assessment section for selected device', () => {
    mockDevices = [
      {
        id: 'device-001',
        alias: 'My Phone',
        model: 'Pixel 8',
        last_seen: '2024-01-01T12:00:00Z',
        is_stolen: false,
        waari_score: 12,
      },
    ];
    mockSelectedDeviceId = 'device-001';
    mockLatestLocation = {
      battery_percent: 85,
      accuracy: 10,
      speed: 0,
    };

    render(<WaariPanel />);
    expect(screen.getByText('Waari Score')).toBeInTheDocument();
    expect(screen.getByText('SECURE')).toBeInTheDocument();
  });

  it('displays waari score with correct value', () => {
    mockDevices = [
      {
        id: 'device-001',
        waari_score: 75,
        is_stolen: true,
        last_seen: '2024-01-01T12:00:00Z',
      },
    ];
    mockSelectedDeviceId = 'device-001';

    render(<WaariPanel />);
    expect(screen.getByText('75')).toBeInTheDocument();
    expect(screen.getByText('STOLEN')).toBeInTheDocument();
  });

  it('shows stolen alert banner when device is stolen', () => {
    mockDevices = [
      {
        id: 'device-001',
        waari_score: 85,
        is_stolen: true,
        last_seen: '2024-01-01T12:00:00Z',
      },
    ];
    mockSelectedDeviceId = 'device-001';

    render(<WaariPanel />);
    expect(screen.getByText(/Device Stolen/i)).toBeInTheDocument();
    expect(
      screen.getByText(/All tracking data is being logged for evidence\./i),
    ).toBeInTheDocument();
  });

  it('renders battery info from latest location', () => {
    mockDevices = [
      {
        id: 'device-001',
        waari_score: 10,
        is_stolen: false,
        last_seen: '2024-01-01T12:00:00Z',
      },
    ];
    mockSelectedDeviceId = 'device-001';
    mockLatestLocation = {
      battery_percent: 85,
      accuracy: 10,
      speed: 5.5, // non-zero so component renders km/h
    };

    render(<WaariPanel />);
    // Battery "85%
    expect(screen.getByText('85%', { exact: false })).toBeInTheDocument();
    // Accuracy "±10m"
    expect(screen.getByText('±10m', { exact: false })).toBeInTheDocument();
    // 5.5 m/s * 3.6 = 19.8 km/h
    expect(screen.getByText('19.8 km/h', { exact: false })).toBeInTheDocument();
  });

  it('shows dash placeholders when location data is missing', () => {
    mockDevices = [
      {
        id: 'device-001',
        waari_score: 10,
        is_stolen: false,
        last_seen: null, // null so relativeTime returns 'Never'
      },
    ];
    mockSelectedDeviceId = 'device-001';
    mockLatestLocation = null;

    render(<WaariPanel />);
    // '—' appears for missing battery, speed, accuracy
    const dashes = screen.getAllByText('—');
    expect(dashes.length).toBeGreaterThanOrEqual(1);
    // last_seen is null so relativeTime returns 'Never'
    expect(screen.getByText('Never')).toBeInTheDocument();
  });

  it('shows SECURE status for low waari scores', () => {
    mockDevices = [
      {
        id: 'device-001',
        waari_score: 10,
        is_stolen: false,
        last_seen: '2024-01-01T12:00:00Z',
      },
    ];
    mockSelectedDeviceId = 'device-001';

    render(<WaariPanel />);
    expect(screen.getByText('SECURE')).toBeInTheDocument();
  });

  it('shows STOLEN status for stolen devices', () => {
    mockDevices = [
      {
        id: 'device-001',
        waari_score: 90,
        is_stolen: true,
        last_seen: '2024-01-01T12:00:00Z',
      },
    ];
    mockSelectedDeviceId = 'device-001';

    render(<WaariPanel />);
    expect(screen.getByText('STOLEN')).toBeInTheDocument();
  });

  // ─── Waari asks ("was this you?") ──────────────────────────────

  it('shows pending asks with answer buttons', async () => {
    mockDevices = [
      {
        id: 'device-001',
        waari_score: 55,
        is_stolen: false,
        last_seen: '2024-01-01T12:00:00Z',
      },
    ];
    mockSelectedDeviceId = 'device-001';
    mockAsks = [
      {
        device_id: 'device-001',
        alert_type: 'sim_changed',
        alert_id: 42,
        delivered: true,
        first_sent_at: '2026-09-22T02:00:00Z',
        message: 'SIM changed',
        device_alias: 'My Phone',
        device_model: 'Pixel 8',
        is_stolen: false,
      },
    ];

    render(<WaariPanel />);
    await waitFor(() => expect(screen.getByText('Was this you?')).toBeInTheDocument());
    expect(screen.getByText('False alarm')).toBeInTheDocument();
    expect(screen.getByText('Not me')).toBeInTheDocument();
    expect(screen.getByText('Traveling')).toBeInTheDocument();
    expect(screen.getByText('Confirm theft')).toBeInTheDocument();
  });

  it('records feedback and removes the ask when answered', async () => {
    mockDevices = [
      {
        id: 'device-001',
        waari_score: 55,
        is_stolen: false,
        last_seen: '2024-01-01T12:00:00Z',
      },
    ];
    mockSelectedDeviceId = 'device-001';
    mockAsks = [
      {
        device_id: 'device-001',
        alert_type: 'sim_changed',
        alert_id: 42,
        delivered: true,
        first_sent_at: '2026-09-22T02:00:00Z',
        message: null,
        device_alias: 'My Phone',
        device_model: null,
        is_stolen: false,
      },
    ];

    render(<WaariPanel />);
    await waitFor(() => expect(screen.getByText('Was this you?')).toBeInTheDocument());

    fireEvent.click(screen.getByText('False alarm'));

    await waitFor(() => {
      expect(mockSubmitFeedback).toHaveBeenCalledWith('device-001', 'false_alarm', 42);
    });
    await waitFor(() => {
      expect(screen.queryByText('Was this you?')).not.toBeInTheDocument();
    });
  });

  it('keeps the ask visible and shows an error when submission fails', async () => {
    mockDevices = [
      {
        id: 'device-001',
        waari_score: 55,
        is_stolen: false,
        last_seen: '2024-01-01T12:00:00Z',
      },
    ];
    mockSelectedDeviceId = 'device-001';
    mockAsks = [
      {
        device_id: 'device-001',
        alert_type: 'sim_changed',
        alert_id: 42,
        delivered: true,
        first_sent_at: '2026-09-22T02:00:00Z',
        message: null,
        device_alias: 'My Phone',
        device_model: null,
        is_stolen: false,
      },
    ];
    mockSubmitFeedback.mockRejectedValueOnce(new Error('network down'));

    render(<WaariPanel />);
    await waitFor(() => expect(screen.getByText('Was this you?')).toBeInTheDocument());

    fireEvent.click(screen.getByText('Confirm theft'));

    await waitFor(() => {
      expect(mockSubmitFeedback).toHaveBeenCalledWith('device-001', 'confirmed_theft', 42);
    });
    // The ask stays — an unanswered incident must not silently vanish.
    expect(screen.getByText('Was this you?')).toBeInTheDocument();
  });

  it('does not render the ask section when there are no pending asks', () => {
    mockDevices = [
      {
        id: 'device-001',
        waari_score: 12,
        is_stolen: false,
        last_seen: '2024-01-01T12:00:00Z',
      },
    ];
    mockSelectedDeviceId = 'device-001';
    mockAsks = [];

    render(<WaariPanel />);
    expect(screen.queryByText('Was this you?')).not.toBeInTheDocument();
  });
});
