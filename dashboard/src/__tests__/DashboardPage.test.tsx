/**
 * @jest-environment jsdom
 *
 * First coverage for the dashboard page itself — the app's main surface, which
 * had none. Two behaviours are pinned here:
 *
 *  1. The hydration gate. Nothing interactive renders until the persisted store
 *     has rehydrated, so a cold load cannot flash controls whose state (which
 *     sidebar, which device) is not known yet.
 *
 *  2. The desktop menu/sidebar invariant. The floating command menu is never
 *     offered while the sidebar is open, and the page closes it when the
 *     sidebar opens. `sidebarOpen` lives in the store and is toggled by the
 *     layout's Sidebar, not by this page, so the page has to react to it
 *     changing from outside — that reaction is the `useEffect` near the top of
 *     DashboardPage.
 *
 * On that effect's dependency array: with a stale array the *reachable*
 * behaviour is identical, because the toggle that opens the menu is itself only
 * rendered while the sidebar is closed. Nothing here can tell the two versions
 * apart, and this file does not claim to — what enforces the array is the
 * blocking `--max-warnings=0` lint gate (D24 in docs/SYSTEM_PLAN.md). What
 * these tests do guard is the invariant: remove the effect, or break its
 * condition, and they fail.
 */
import { describe, it, expect, jest, beforeEach } from '@jest/globals';
import { render, screen, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom/jest-globals';

// ─── matchMedia — the page derives `isMobile` from a media query ───────────
// matches:false puts every test in the desktop layout, where the menu and the
// sidebar both exist.
Object.defineProperty(window, 'matchMedia', {
  writable: true,
  value: jest.fn().mockImplementation((query: unknown) => ({
    matches: false,
    media: query,
    onchange: null,
    addListener: jest.fn(),
    removeListener: jest.fn(),
    addEventListener: jest.fn(),
    removeEventListener: jest.fn(),
    dispatchEvent: jest.fn(),
  })),
});

// ─── Store ────────────────────────────────────────────────────────────────
// Mutable so a test can flip `sidebarOpen` the way the layout does, then
// re-render and assert the page reacted.
let mockSidebarOpen = false;
let mockHasHydrated = true;
let mockActiveTab = 'sentinel';
let mockIsConnected = true;
const mockSetSidebarOpen = jest.fn();
const mockSetActiveTab = jest.fn();

jest.mock('@/store/useStore', () => ({
  useStore: jest.fn(() => ({
    activeTab: mockActiveTab,
    setActiveTab: mockSetActiveTab,
    devices: [] as any[],
    selectedDeviceId: null,
    _hasHydrated: mockHasHydrated,
    setSidebarOpen: mockSetSidebarOpen,
    sidebarOpen: mockSidebarOpen,
    isConnected: mockIsConnected,
  })),
}));

jest.mock('@/lib/utils', () => ({
  cn: jest.fn((...classes: any[]) => classes.filter(Boolean).join(' ')),
  isOnline: jest.fn(() => true),
  deviceDisplayName: jest.fn((d: any) => d.alias || d.id),
  relativeTime: jest.fn(() => '5m ago'),
}));

// ─── Children ─────────────────────────────────────────────────────────────
// The map pulls in Leaflet and the panels each mount their own data layer.
// Neither is what this file is about, so they are stubbed to a marker.
jest.mock('@/components/map/MapView', () => ({
  MapView: () => <div data-testid="map-view" />,
}));
jest.mock('@/components/map/FloatingActions', () => ({ FloatingActions: () => null }));
jest.mock('@/components/layout/DeviceDrawer', () => ({ DeviceDrawer: () => null }));
jest.mock('@/components/ui/BottomSheet', () => ({
  BottomSheet: ({ children }: any) => <div data-testid="bottom-sheet">{children}</div>,
}));
jest.mock('@/components/ui/MobileTabBar', () => ({ MobileTabBar: () => null }));
jest.mock('@/components/ui/Tabs', () => ({ Tabs: () => <div data-testid="tabs" /> }));
jest.mock('@/components/ErrorBoundary', () => ({
  ErrorBoundary: ({ children }: any) => <div>{children}</div>,
}));
jest.mock('@/components/panels/SentinelPanel', () => ({ SentinelPanel: () => null }));
jest.mock('@/components/panels/EvidencePanel', () => ({ EvidencePanel: () => null }));
jest.mock('@/components/panels/GeofencePanel', () => ({ GeofencePanel: () => null }));
jest.mock('@/components/panels/ErrorPanel', () => ({ ErrorPanel: () => null }));
jest.mock('@/components/commands/CommandPanel', () => ({ CommandPanel: () => null }));
jest.mock('@/components/media/MediaGallery', () => ({ MediaGallery: () => null }));
jest.mock('@/components/devices/DevicePanel', () => ({ DevicePanel: () => null }));

import DashboardPage from '@/app/dashboard/page';

describe('DashboardPage', () => {
  beforeEach(() => {
    jest.clearAllMocks();
    mockSidebarOpen = false;
    mockHasHydrated = true;
    mockActiveTab = 'sentinel';
    mockIsConnected = true;
  });

  it('renders no interactive chrome until the store has rehydrated', () => {
    mockHasHydrated = false;
    render(<DashboardPage />);

    // The skeleton is shown instead — no menu, no panel toggle, no map.
    expect(screen.queryByLabelText('Open menu')).not.toBeInTheDocument();
    expect(screen.queryByLabelText('Open panel')).not.toBeInTheDocument();
    expect(screen.queryByTestId('map-view')).not.toBeInTheDocument();
  });

  it('renders the desktop shell once hydrated', () => {
    render(<DashboardPage />);

    expect(screen.getByTestId('map-view')).toBeInTheDocument();
    expect(screen.getByLabelText('Open menu')).toBeInTheDocument();
    expect(screen.getByLabelText('Open panel')).toBeInTheDocument();
  });

  it('opens and closes the command menu from the toggle', () => {
    render(<DashboardPage />);

    expect(screen.queryByText('Command Center')).not.toBeInTheDocument();

    fireEvent.click(screen.getByLabelText('Open menu'));
    expect(screen.getByText('Command Center')).toBeInTheDocument();

    fireEvent.click(screen.getByLabelText('Open menu'));
    expect(screen.queryByText('Command Center')).not.toBeInTheDocument();
  });

  it('does not offer the menu toggle while the sidebar is open', () => {
    mockSidebarOpen = true;
    render(<DashboardPage />);

    // The toggle is the only way to open the menu, so hiding it is what keeps
    // the two from ever covering each other.
    expect(screen.queryByLabelText('Open menu')).not.toBeInTheDocument();
    expect(screen.queryByText('Command Center')).not.toBeInTheDocument();
  });

  it('closes the command menu when the sidebar opens', () => {
    const { rerender } = render(<DashboardPage />);

    fireEvent.click(screen.getByLabelText('Open menu'));
    expect(screen.getByText('Command Center')).toBeInTheDocument();

    // The sidebar lives in the dashboard layout, so this flips from outside
    // the page — exactly the case the effect exists for.
    mockSidebarOpen = true;
    rerender(<DashboardPage />);

    expect(screen.queryByText('Command Center')).not.toBeInTheDocument();
  });

  it('shows the right panel once its toggle is used', () => {
    render(<DashboardPage />);

    // The toggle is only rendered while the panel is closed.
    fireEvent.click(screen.getByLabelText('Open panel'));
    expect(screen.queryByLabelText('Open panel')).not.toBeInTheDocument();
    expect(screen.getByLabelText('Close panel')).toBeInTheDocument();
  });
});
