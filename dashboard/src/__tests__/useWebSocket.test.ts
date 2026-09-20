/**
 * @jest-environment jsdom
 */
import { describe, it, expect, jest, beforeEach, afterEach } from '@jest/globals';
import { renderHook, act, cleanup } from '@testing-library/react';
import '@testing-library/jest-dom/jest-globals';

// ─── Typed handle for the mocked store module ───────────────────────────
// jest.requireMock returns `unknown`; this cast restores the surface the
// tests actually use (getState/setState static methods on the zustand mock).
type UseStoreMockModule = {
  useStore: {
    getState: jest.Mock;
    setState: jest.Mock;
  };
};

// ─── Fresh WebSocket mock per test (getter/setter pattern) ──────────────
let mockWsSend: jest.Mock;
let mockWsClose: jest.Mock;
let mockWsOnopen: ((event: any) => void) | null;
let mockWsOnclose: ((event: any) => void) | null;
let mockWsOnerror: ((event: any) => void) | null;
let mockWsOnmessage: ((event: any) => void) | null;
let mockWsReadyState: number;

function createMockWs() {
  mockWsSend = jest.fn();
  mockWsClose = jest.fn();
  mockWsOnopen = null;
  mockWsOnclose = null;
  mockWsOnerror = null;
  mockWsOnmessage = null;
  mockWsReadyState = 1; // WebSocket.OPEN
  return {
    get onopen() {
      return mockWsOnopen;
    },
    set onopen(fn) {
      mockWsOnopen = fn;
    },
    get onclose() {
      return mockWsOnclose;
    },
    set onclose(fn) {
      mockWsOnclose = fn;
    },
    get onerror() {
      return mockWsOnerror;
    },
    set onerror(fn) {
      mockWsOnerror = fn;
    },
    get onmessage() {
      return mockWsOnmessage;
    },
    set onmessage(fn) {
      mockWsOnmessage = fn;
    },
    send: mockWsSend,
    close: mockWsClose,
    get readyState() {
      return mockWsReadyState;
    },
    set readyState(v) {
      mockWsReadyState = v;
    },
  };
}

// ─── Mutable mock state for the store ───────────────────────────────────
// These are read at renderHook time (inside the jest.fn callback),
// NOT at jest.mock factory time — so no TDZ issue despite jest.mock hoisting.
let mockIsConnected = false;
let mockServerUrl = 'https://api.magneetar.me';
let mockApiKey = 'test-api-key';

const mockAddAlert = jest.fn();
const mockSetDevices = jest.fn();
const mockSetLocations = jest.fn();
const mockSetCommands = jest.fn();
const mockApplyCommandAck = jest.fn();
const mockSetConnected = jest.fn();

// useStore.getState() and useStore.setState() must be static properties
// on the function itself (matching zustand's API), NOT inside the selector
// return value. The inner function CAN access outer variables because it
// runs at render time, not at module-init time.
jest.mock('@/store/useStore', () => {
  const storeFn: any = jest.fn((selector: any) => {
    // These are evaluated at renderHook time — safely past TDZ
    const state: any = {
      serverUrl: mockServerUrl,
      apiKey: mockApiKey,
      isConnected: mockIsConnected,
      isAuthenticated: true,
      devices: [],
      selectedDeviceId: null,
      locations: [],
      latestLocation: null,
      followDevice: true,
      mapCenter: [9.082, 8.6753],
      addAlert: mockAddAlert,
      setDevices: mockSetDevices,
      setLocations: mockSetLocations,
      setCommands: mockSetCommands,
      applyCommandAck: mockApplyCommandAck,
      setConnected: mockSetConnected,
    };
    return selector ? selector(state) : state;
  });
  // Static methods on the function itself (zustand pattern)
  storeFn.getState = jest.fn().mockReturnValue({
    devices: [],
    selectedDeviceId: null,
    followDevice: true,
    mapCenter: [9.082, 8.6753] as [number, number],
    locations: [],
  });
  storeFn.setState = jest.fn();
  return { useStore: storeFn };
});

import { useWebSocket } from '@/hooks/useWebSocket';

describe('useWebSocket Hook', () => {
  let mockWebSocket: jest.Mock;

  beforeEach(() => {
    jest.clearAllMocks();
    mockIsConnected = false;
    mockServerUrl = 'https://api.magneetar.me';
    mockApiKey = 'test-api-key';

    // Create fresh WebSocket mock
    const wsInstance = createMockWs();
    mockWebSocket = jest.fn(() => wsInstance);
    (globalThis as any).WebSocket = mockWebSocket;

    // Reset getState/setState to default values
    const useStoreModule = jest.requireMock('@/store/useStore') as UseStoreMockModule;
    useStoreModule.useStore.getState.mockReturnValue({
      devices: [],
      selectedDeviceId: null,
      followDevice: true,
      mapCenter: [9.082, 8.6753] as [number, number],
      locations: [],
    });
    useStoreModule.useStore.setState.mockClear();
  });

  afterEach(() => {
    cleanup();
  });

  it('does not connect when store isConnected is false', () => {
    mockIsConnected = false;
    renderHook(() => useWebSocket());
    expect(mockWebSocket).not.toHaveBeenCalled();
  });

  it('connects when store isConnected becomes true', () => {
    mockIsConnected = true;
    renderHook(() => useWebSocket());

    // The hook has two useEffects that both call connect() on mount
    expect(mockWebSocket).toHaveBeenCalledTimes(2);
    // Server URL gets converted from https → wss, and the JWT is passed as a
    // ?token= query param (the server rejects anonymous connections).
    const expectedWsUrl = `wss://api.magneetar.me/ws/dashboard?token=${encodeURIComponent(mockApiKey)}`;
    expect(mockWebSocket).toHaveBeenCalledWith(expectedWsUrl);
  });

  it('sends no auth frame on open — auth is carried in the URL token', () => {
    mockIsConnected = true;
    renderHook(() => useWebSocket());

    act(() => {
      mockWsOnopen?.(new Event('open'));
    });

    // The old client sent an 'auth' message the server ignored. Now the JWT
    // lives in the ?token= query param, so nothing must be sent on open.
    expect(mockWsSend).not.toHaveBeenCalled();
  });

  it('handles location messages from WebSocket', () => {
    const useStoreModule = jest.requireMock('@/store/useStore') as UseStoreMockModule;
    const testDevice = {
      id: 'device-001',
      lat: null,
      lng: null,
      battery_percent: null,
      is_online: false,
      last_seen: '',
    };
    useStoreModule.useStore.getState.mockReturnValue({
      devices: [testDevice],
      selectedDeviceId: 'device-001',
      followDevice: true,
      mapCenter: [9.082, 8.6753] as [number, number],
      locations: [],
    });

    mockIsConnected = true;
    renderHook(() => useWebSocket());

    act(() => {
      mockWsOnopen?.(new Event('open'));
    });

    const locationData = {
      type: 'location',
      data: {
        device_id: 'device-001',
        lat: 9.082,
        lng: 8.6753,
        speed: 0,
        battery: 85,
        timestamp: '2024-01-01T12:00:00Z',
        provider: 'gps',
        sentinel_score: 12,
        threat_level: 'safe',
      },
    };

    act(() => {
      mockWsOnmessage?.({ data: JSON.stringify(locationData) });
    });

    // The location handler calls useStore.setState internally
    expect(useStoreModule.useStore.setState).toHaveBeenCalled();
    // location !== alert
    expect(mockAddAlert).not.toHaveBeenCalled();
  });

  it('applies command_ack messages to the store immediately', () => {
    // Regression (shipped once): the command_ack handler was EMPTY, so a
    // successfully executed command kept showing PENDING on the dashboard
    // until the next 10s history poll. The ack must now flip the row's
    // status the moment it arrives over the socket.
    mockIsConnected = true;
    renderHook(() => useWebSocket());

    act(() => {
      mockWsOnopen?.(new Event('open'));
    });

    const ackData = {
      type: 'command_ack',
      data: {
        command_id: 123,
        device_id: 'device-001',
        status: 'executed',
        failure_reason: null,
      },
    };

    act(() => {
      mockWsOnmessage?.({ data: JSON.stringify(ackData) });
    });

    expect(mockApplyCommandAck).toHaveBeenCalledWith(123, 'executed', null);
  });

  it('applies failed command_ack with the failure reason', () => {
    mockIsConnected = true;
    renderHook(() => useWebSocket());

    act(() => {
      mockWsOnopen?.(new Event('open'));
    });

    act(() => {
      mockWsOnmessage?.({
        data: JSON.stringify({
          type: 'command_ack',
          data: { command_id: 7, status: 'failed', failure_reason: 'Microphone muted' },
        }),
      });
    });

    expect(mockApplyCommandAck).toHaveBeenCalledWith(7, 'failed', 'Microphone muted');
  });

  it('ignores malformed command_ack messages', () => {
    mockIsConnected = true;
    renderHook(() => useWebSocket());

    act(() => {
      mockWsOnopen?.(new Event('open'));
    });

    expect(() => {
      act(() => {
        mockWsOnmessage?.({
          data: JSON.stringify({ type: 'command_ack', data: { status: 'executed' } }),
        });
      });
    }).not.toThrow();
    expect(mockApplyCommandAck).not.toHaveBeenCalled();
  });

  it('handles alert messages from WebSocket', () => {
    mockIsConnected = true;
    renderHook(() => useWebSocket());

    act(() => {
      mockWsOnopen?.(new Event('open'));
    });

    const alertData = {
      type: 'alert',
      data: {
        device_id: 'device-001',
        alert_type: 'offline',
        message: 'Device went offline',
        timestamp: '2024-01-01T12:00:00Z',
        severity: 'warning',
      },
    };

    act(() => {
      mockWsOnmessage?.({ data: JSON.stringify(alertData) });
    });

    expect(mockAddAlert).toHaveBeenCalledWith(
      expect.objectContaining({
        device_id: 'device-001',
        type: 'offline',
        message: 'Device went offline',
      }),
    );
  });

  it('handles pong messages without errors', () => {
    mockIsConnected = true;
    renderHook(() => useWebSocket());

    act(() => {
      mockWsOnopen?.(new Event('open'));
    });

    expect(() => {
      act(() => {
        mockWsOnmessage?.({ data: JSON.stringify({ type: 'pong' }) });
      });
    }).not.toThrow();
  });

  it('responds to server ping with a pong keepalive', () => {
    // Regression (shipped once): the server sends {type:'ping'} every 30s and
    // prunes connections that don't pong within 90s. The client never
    // responded, so every dashboard connection was dropped and reconnect-
    // looped forever. It must now answer the server keepalive.
    mockIsConnected = true;
    renderHook(() => useWebSocket());

    act(() => {
      mockWsOnopen?.(new Event('open'));
    });
    mockWsSend.mockClear();

    act(() => {
      mockWsOnmessage?.({ data: JSON.stringify({ type: 'ping' }) });
    });

    expect(mockWsSend).toHaveBeenCalledTimes(1);
    expect(mockWsSend).toHaveBeenCalledWith('{"type":"pong"}');
  });

  it('does not reply to pong (only to ping) — no message loop', () => {
    mockIsConnected = true;
    renderHook(() => useWebSocket());

    act(() => {
      mockWsOnopen?.(new Event('open'));
    });
    mockWsSend.mockClear();

    act(() => {
      mockWsOnmessage?.({ data: JSON.stringify({ type: 'pong' }) });
    });

    // A server pong must not trigger a client response (would echo forever).
    expect(mockWsSend).not.toHaveBeenCalled();
  });

  it('disconnect closes WebSocket and clears state', () => {
    mockIsConnected = true;
    const { result } = renderHook(() => useWebSocket());

    act(() => {
      mockWsOnopen?.(new Event('open'));
    });

    act(() => {
      result.current.disconnect();
    });

    expect(mockWsClose).toHaveBeenCalled();
    expect(result.current.connected).toBe(false);
  });

  it('attempts reconnect on close when store is still connected', () => {
    jest.useFakeTimers();
    mockIsConnected = true;
    renderHook(() => useWebSocket());

    act(() => {
      mockWsOnopen?.(new Event('open'));
    });

    // Simulate close — triggers:
    //   1. setWsConnected(false) + reconnect timer
    //   2. Second useEffect fires during act flush, calling connect() again
    act(() => {
      mockWsOnclose?.(new CloseEvent('close', { code: 1006, reason: 'Abnormal' }));
    });

    // Advance the reconnect timer
    act(() => {
      jest.advanceTimersByTime(1500);
    });

    // 2 (mount: two effects) + 1 (effect after close) + 1 (timer) = 4
    expect(mockWebSocket).toHaveBeenCalledTimes(4);

    jest.useRealTimers();
  });

  it('send method is exposed and works after open', () => {
    mockIsConnected = true;
    const { result } = renderHook(() => useWebSocket());

    // send should be a function
    expect(typeof result.current.send).toBe('function');

    // Trigger onopen
    act(() => {
      mockWsOnopen?.(new Event('open'));
    });

    // No auth frame is sent (auth is in the URL token)
    expect(mockWsSend).not.toHaveBeenCalled();

    // Call send — it should not throw (wsRef state handled internally)
    expect(() => {
      act(() => {
        result.current.send({ type: 'ping', data: {} });
      });
    }).not.toThrow();
  });

  it('exposes connected state as false when not connected', () => {
    mockIsConnected = false;
    const { result } = renderHook(() => useWebSocket());
    expect(result.current.connected).toBe(false);
  });
});
