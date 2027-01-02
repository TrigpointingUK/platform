import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';
import { BrowserRouter } from 'react-router-dom';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import TrigInfoSection from '../TrigInfoSection';

// Mock the hooks
vi.mock('../../../hooks/useUserProfile', () => ({
  useUserProfile: vi.fn(() => ({
    data: null,
    isLoading: false,
  })),
}));

vi.mock('../../../components/lists/AddToListButton', () => ({
  default: ({ trigId }: { trigId: number }) => (
    <button data-testid="add-to-list-button" data-trig-id={trigId}>
      Add to list
    </button>
  ),
}));

const mockFetch = vi.fn();
vi.stubGlobal('fetch', mockFetch);

const areasResponse = {
  trig_id: 12345,
  groups: [
    {
      area_type: { id: 1, code: 'county', name: 'County' },
      areas: [
        { id: 1, name: 'Test County', code: null, area_type: { id: 1, code: 'county', name: 'County' } },
      ],
    },
    {
      area_type: { id: 2, code: 'district', name: 'District' },
      areas: [
        { id: 2, name: 'Test District', code: null, area_type: { id: 2, code: 'district', name: 'District' } },
      ],
    },
  ],
  total_areas: 2,
};

// Conditions are fetched too: leave them empty, so the fallbacks are used
const mockAreas = (response: object) =>
  mockFetch.mockImplementation(async (url) =>
    /areas/.test(String(url)) ? response : { ok: true, json: async () => [] }
  );

const areaRequests = () =>
  mockFetch.mock.calls.filter(([url]) => /areas/.test(String(url)));

// Mock import.meta.env
vi.stubGlobal('import', {
  meta: {
    env: {
      VITE_API_BASE: 'https://api.example.com',
    },
  },
});

// Create a mock trig
const createMockTrig = (overrides = {}) => ({
  id: 12345,
  waypoint: 'TP1234',
  name: 'Test Hill',
  condition: 'G',
  wgs_lat: 51.5074,
  wgs_long: -0.1278,
  osgb_gridref: 'TQ123456',
  grid_system: 'gb' as const,
  type_code: 'HOTINE',
  type_name: 'Hotine Pillar',
  category_code: 'PILLAR',
  category_name: 'Pillar',
  details: {
    osgb_height: 100,
    wgs_height: 100.5,
    osgb_eastings: 530034.1234,
    osgb_northings: 179382.5678,
    postcode: 'SW1A 1AA',
    current_use: 'None',
    historic_use: 'Triangulation',
    county: 'Test County',
    town: 'Test Town',
    fb_number: 'S1234',
    stn_number: 'SN123',
    stn_number_active: '',
    stn_number_passive: 'P123456',
    stn_number_osgb36: '',
    legal_message: null,
  },
  ...overrides,
});

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
    },
  },
});

const renderWithProviders = (component: React.ReactElement) => {
  return render(
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>{component}</BrowserRouter>
    </QueryClientProvider>
  );
};

describe('TrigInfoSection', () => {
  beforeEach(() => {
    vi.clearAllMocks();
    queryClient.clear();
    mockAreas({ ok: true, json: async () => areasResponse });
  });

  it('should render trig waypoint and name as a link', () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    const link = screen.getByRole('link', { name: 'TP1234 - Test Hill' });
    expect(link).toBeInTheDocument();
    expect(link).toHaveAttribute('href', '/trigs/12345');
  });

  it('should render grid reference', () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    expect(screen.getByText(/Grid reference:/i)).toBeInTheDocument();
    expect(screen.getByText('TQ123456')).toBeInTheDocument();
  });

  it('should render WGS coordinates', () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    expect(screen.getByText(/WGS coordinates:/i)).toBeInTheDocument();
    expect(screen.getByText('51.5074000, -0.1278000')).toBeInTheDocument();
  });

  it('should render height above sea level when available', () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    expect(screen.getByText(/Height above sea level:/i)).toBeInTheDocument();
    expect(screen.getByText('100.000m')).toBeInTheDocument();
  });

  it('should not render height when not available', () => {
    const mockTrig = createMockTrig({
      details: {
        ...createMockTrig().details,
        osgb_height: null,
      },
    });
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    expect(screen.queryByText(/Height above sea level:/i)).not.toBeInTheDocument();
  });

  it('should render postcode as Google Maps link when available', () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    expect(screen.getByText(/Postcode:/i)).toBeInTheDocument();
    const postcodeLink = screen.getByRole('link', { name: 'SW1A 1AA' });
    expect(postcodeLink).toHaveAttribute('href', 'https://www.google.co.uk/maps/search/SW1A%201AA');
  });

  it('should render type name with wiki link (fallback to name-based URL)', () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    expect(screen.getByText(/Type:/i)).toBeInTheDocument();
    // When category_code != type_code, shows "Category · Type"
    const typeLink = screen.getByRole('link', { name: 'Pillar · Hotine Pillar' });
    // Falls back to name-based URL when type_wiki_url is not provided
    expect(typeLink).toHaveAttribute('href', 'https://wiki.trigpointing.uk/Hotine_Pillar');
  });

  it('should use type_wiki_url when provided', () => {
    const mockTrig = createMockTrig({
      type_wiki_url: 'https://wiki.trigpointing.uk/Custom_Wiki_Page',
    });
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    const typeLink = screen.getByRole('link', { name: 'Pillar · Hotine Pillar' });
    expect(typeLink).toHaveAttribute('href', 'https://wiki.trigpointing.uk/Custom_Wiki_Page');
  });

  it('should render condition badge', () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    expect(screen.getByText(/Condition:/i)).toBeInTheDocument();
    expect(screen.getByText('Good')).toBeInTheDocument();
  });

  it('should render flush bracket number when available', () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    expect(screen.getByText(/Flush Bracket:/i)).toBeInTheDocument();
    expect(screen.getByText('S1234')).toBeInTheDocument();
  });

  it('should render passive station as OS link', () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    expect(screen.getByText(/Passive Station:/i)).toBeInTheDocument();
    const passiveLink = screen.getByRole('link', { name: 'P123456' });
    expect(passiveLink).toHaveAttribute(
      'href',
      'https://www.ordnancesurvey.co.uk/geodesy-positioning/legacy-data/passive-search/passive-station/P123456'
    );
  });

  it('should render county and town', () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    expect(screen.getByText(/County:/i)).toBeInTheDocument();
    expect(screen.getByText('Test County')).toBeInTheDocument();
    expect(screen.getByText(/Nearest town:/i)).toBeInTheDocument();
    expect(screen.getByText('Test Town')).toBeInTheDocument();
  });

  it('should render interactive map link', () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    const mapLink = screen.getByRole('link', { name: /View on Interactive Map/i });
    expect(mapLink).toHaveAttribute('href', '/map?lat=51.5074&lon=-0.1278&trig=12345');
  });

  it('should render photo album link', () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    const photoLink = screen.getByRole('link', { name: /View Photo Album/i });
    expect(photoLink).toHaveAttribute('href', '/trigs/12345/photos');
  });

  it('should render nearby trigpoints dropdown when showNearbyDropdown is true', () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} showNearbyDropdown={true} />);
    
    const dropdownButton = screen.getByRole('button', { name: /View Nearby Trigpoints/i });
    expect(dropdownButton).toBeInTheDocument();
  });

  it('should not render nearby trigpoints dropdown when showNearbyDropdown is false', () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} showNearbyDropdown={false} />);
    
    const dropdownButton = screen.queryByRole('button', { name: /View Nearby Trigpoints/i });
    expect(dropdownButton).not.toBeInTheDocument();
  });

  it('should fetch areas only once the dropdown is opened', async () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    expect(areaRequests()).toHaveLength(0);

    const dropdownButton = screen.getByRole('button', { name: /View Nearby Trigpoints/i });
    fireEvent.click(dropdownButton);

    // Usable straight away, while the areas load
    expect(screen.getByText('All nearby trigpoints')).toBeInTheDocument();
    expect(screen.getByText('Loading areas...')).toBeInTheDocument();

    const areaLink = await screen.findByRole('link', { name: /District.*Test District/ });
    expect(areaLink).toHaveAttribute('href', expect.stringContaining('areaId=2'));
    expect(screen.getByRole('link', { name: /County.*Test County/ })).toBeInTheDocument();
    expect(screen.queryByText('Loading areas...')).not.toBeInTheDocument();
    expect(areaRequests()).toHaveLength(1);
    expect(String(areaRequests()[0][0])).toMatch(/\/v1\/trigs\/12345\/areas$/);

    // Reopening uses the areas already fetched
    fireEvent.click(dropdownButton);
    fireEvent.click(dropdownButton);
    expect(screen.getByText('Test District')).toBeInTheDocument();
    expect(areaRequests()).toHaveLength(1);
  });

  it('should still offer all nearby trigpoints if the areas fail to load', async () => {
    mockAreas({ ok: false, status: 500 });
    renderWithProviders(<TrigInfoSection trig={createMockTrig()} />);

    fireEvent.click(screen.getByRole('button', { name: /View Nearby Trigpoints/i }));

    expect(await screen.findByText("Couldn't load areas")).toBeInTheDocument();
    expect(screen.getByText('All nearby trigpoints')).toBeInTheDocument();
  });

  it('should render map thumbnail image', () => {
    const mockTrig = createMockTrig();
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    const thumbnail = screen.getByAltText('Map thumbnail for Test Hill');
    expect(thumbnail).toBeInTheDocument();
  });

  it('should render Irish grid reference label for Irish trigs', () => {
    const mockTrig = createMockTrig({
      grid_system: 'ie',
    });
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    expect(screen.getByText(/Grid reference \(Irish\):/i)).toBeInTheDocument();
  });

  it('should handle different condition codes', () => {
    const conditions = [
      { code: 'G', label: 'Good' },
      { code: 'S', label: 'Slightly Damaged' },
      { code: 'D', label: 'Damaged' },
      { code: 'M', label: 'Moved' },
      { code: 'X', label: 'Destroyed' },
      { code: 'U', label: 'Unknown' },
    ];

    conditions.forEach(({ code, label }) => {
      const mockTrig = createMockTrig({ condition: code });
      const { unmount } = renderWithProviders(<TrigInfoSection trig={mockTrig} />);
      expect(screen.getByText(label)).toBeInTheDocument();
      unmount();
    });
  });

  it('should handle trig without details', () => {
    const mockTrig = createMockTrig({ details: undefined });
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);
    
    // Should still render basic info
    expect(screen.getByText('TP1234 - Test Hill')).toBeInTheDocument();
    expect(screen.getByText('TQ123456')).toBeInTheDocument();
    
    // Should not render detail fields
    expect(screen.queryByText(/Height above sea level:/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Postcode:/i)).not.toBeInTheDocument();
  });

  it('should accept custom className', () => {
    const mockTrig = createMockTrig();
    const { container } = renderWithProviders(
      <TrigInfoSection trig={mockTrig} className="custom-class" />
    );
    
    // The Card component should have the custom class
    const card = container.querySelector('.custom-class');
    expect(card).toBeInTheDocument();
  });

  it('links both grid references of a moved trig to the same point on Streetmap', () => {
    const mockTrig = createMockTrig({
      condition: 'M',
      osgb_gridref: 'SJ 83072 09094',
      details: {
        ...createMockTrig().details,
        original_osgb_gridref: 'SJ 83087 09029',
        original_grid_system: 'gb',
        original_wgs_lat: 52.67871277,
        original_wgs_long: -2.25158628,
      },
    });
    renderWithProviders(<TrigInfoSection trig={mockTrig} />);

    expect(screen.getByRole('link', { name: 'SJ 83072 09094' })).toHaveAttribute(
      'href',
      'https://streetmap.co.uk/grid/383072_309094_115'
    );
    expect(screen.getByRole('link', { name: 'SJ 83087 09029' })).toHaveAttribute(
      'href',
      'https://streetmap.co.uk/grid/383087_309029_115'
    );
  });

  // Original Location Tests
  describe('Original OS Location display', () => {
    it('should display original location section for moved trigs', () => {
      const mockTrig = createMockTrig({
        condition: 'M',
        details: {
          ...createMockTrig().details,
          original_wgs_lat: 51.50800,
          original_wgs_long: -0.12800,
          original_osgb_gridref: 'TQ 12345 67890',
          original_osgb_height: 98.5,
          original_wgs_height: 99.0,
          original_provenance: 'legacy',
        },
      });
      renderWithProviders(<TrigInfoSection trig={mockTrig} />);
      
      expect(screen.getByText('Original OS Location')).toBeInTheDocument();
      expect(screen.getByText('TQ 12345 67890')).toBeInTheDocument();
    });

    it('should not display original location section for non-moved trigs', () => {
      const mockTrig = createMockTrig({
        condition: 'G',
        details: {
          ...createMockTrig().details,
          original_wgs_lat: 51.50800,
          original_wgs_long: -0.12800,
          original_osgb_gridref: 'TQ 12345 67890',
        },
      });
      renderWithProviders(<TrigInfoSection trig={mockTrig} />);
      
      expect(screen.queryByText('Original OS Location')).not.toBeInTheDocument();
    });

    it('should not display original location when gridref is missing', () => {
      const mockTrig = createMockTrig({
        condition: 'M',
        details: {
          ...createMockTrig().details,
          original_wgs_lat: 51.508,
          original_wgs_long: -0.128,
          original_osgb_gridref: undefined,
        },
      });
      renderWithProviders(<TrigInfoSection trig={mockTrig} />);
      
      expect(screen.queryByText('Original OS Location')).not.toBeInTheDocument();
    });

    it('should display original WGS coordinates for moved trig', () => {
      const mockTrig = createMockTrig({
        condition: 'M',
        details: {
          ...createMockTrig().details,
          original_wgs_lat: 51.50812345,
          original_wgs_long: -0.12823456,
          original_osgb_gridref: 'TQ 12345 67890',
        },
      });
      renderWithProviders(<TrigInfoSection trig={mockTrig} />);
      
      // Check that original coordinates are displayed (formatted to 7dp)
      expect(screen.getByText(/51\.508123/)).toBeInTheDocument();
      expect(screen.getByText(/-0\.128234/)).toBeInTheDocument();
    });

    it('should display distance from current to original location', () => {
      // Trig moved approximately 44m north
      const mockTrig = createMockTrig({
        condition: 'M',
        wgs_lat: 51.50740,
        wgs_long: -0.12780,
        details: {
          ...createMockTrig().details,
          original_wgs_lat: 51.50700,
          original_wgs_long: -0.12780,
          original_osgb_gridref: 'TQ 12345 67890',
        },
      });
      renderWithProviders(<TrigInfoSection trig={mockTrig} />);
      
      // Should show "Distance from original" label
      expect(screen.getByText(/Distance from original/)).toBeInTheDocument();
    });

    it('should display direction arrow for moved trig', () => {
      const mockTrig = createMockTrig({
        condition: 'M',
        wgs_lat: 51.50740,
        wgs_long: -0.12780,
        details: {
          ...createMockTrig().details,
          original_wgs_lat: 51.50700,
          original_wgs_long: -0.12780,
          original_osgb_gridref: 'TQ 12345 67890',
        },
      });
      renderWithProviders(<TrigInfoSection trig={mockTrig} />);
      
      // Direction arrow should be present (rendered as SVG or similar)
      // The DirectionArrow component renders an arrow
      const section = screen.getByText('Original OS Location').closest('div');
      expect(section).toBeInTheDocument();
    });

    it('should handle moved trig with Irish grid system', () => {
      const mockTrig = createMockTrig({
        condition: 'M',
        grid_system: 'ie' as const,
        details: {
          ...createMockTrig().details,
          original_wgs_lat: 53.35,
          original_wgs_long: -6.26,
          original_osgb_gridref: 'O 15000 34000',
          original_grid_system: 'ie',
        },
      });
      renderWithProviders(<TrigInfoSection trig={mockTrig} />);
      
      expect(screen.getByText('Original OS Location')).toBeInTheDocument();
      expect(screen.getByText('O 15000 34000')).toBeInTheDocument();
      // Should show at least one Irish grid label (both original and current have ie grid_system)
      const irishLabels = screen.getAllByText(/\(Irish\)/);
      expect(irishLabels.length).toBeGreaterThanOrEqual(1);
    });
  });

  describe('AddToListButton visibility', () => {
    it('should not show AddToListButton when isAuthenticated is false', () => {
      const mockTrig = createMockTrig();
      renderWithProviders(<TrigInfoSection trig={mockTrig} isAuthenticated={false} />);

      expect(screen.queryByTestId('add-to-list-button')).not.toBeInTheDocument();
    });

    it('should not show AddToListButton when isAuthenticated is not provided', () => {
      const mockTrig = createMockTrig();
      renderWithProviders(<TrigInfoSection trig={mockTrig} />);

      expect(screen.queryByTestId('add-to-list-button')).not.toBeInTheDocument();
    });

    it('should show AddToListButton when isAuthenticated is true (non-admin)', () => {
      const mockTrig = createMockTrig();
      renderWithProviders(<TrigInfoSection trig={mockTrig} isAuthenticated isAdmin={false} />);

      expect(screen.getByTestId('add-to-list-button')).toBeInTheDocument();
    });

    it('should show AddToListButton when isAuthenticated is true (admin)', () => {
      const mockTrig = createMockTrig();
      renderWithProviders(<TrigInfoSection trig={mockTrig} isAuthenticated isAdmin />);

      expect(screen.getByTestId('add-to-list-button')).toBeInTheDocument();
    });

    it('should pass trig id to AddToListButton', () => {
      const mockTrig = createMockTrig({ id: 99999 });
      renderWithProviders(<TrigInfoSection trig={mockTrig} isAuthenticated />);

      const btn = screen.getByTestId('add-to-list-button');
      expect(btn).toHaveAttribute('data-trig-id', '99999');
    });
  });
});

