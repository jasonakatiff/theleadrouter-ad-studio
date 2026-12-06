import React from 'react';
import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { describe, expect, it, vi } from 'vitest';
import {
  CopyVariationsPanel,
  ImageAdsPage,
  ImageGenerationGrid,
  buildComprehensiveImagePrompt,
  buildDefaultCopyPrompt,
} from './client';
import type { CopyVariation, GeneratedImageItem, ImageAdWizardData } from './types';

const mockShowError = vi.fn();
const mockShowSuccess = vi.fn();
const mockAuthFetch = vi.fn();

vi.mock('../../context/ToastContext', () => ({
  useToast: () => ({
    showError: mockShowError,
    showSuccess: mockShowSuccess,
    showWarning: vi.fn(),
    showInfo: vi.fn(),
  }),
}));

vi.mock('../../context/AuthContext', () => ({
  useAuth: () => ({
    authFetch: mockAuthFetch,
    user: { id: 'test-user-1', email: 'test-operator@example.com' },
  }),
}));

vi.mock('../../context/InstallationContext', () => ({
  useInstallation: () => ({
    state: { capabilities: { image_ad_workflow: true } },
    loading: false,
    error: '',
  }),
}));

vi.mock('../../context/BrandContext', () => ({
  useBrands: () => ({
    brands: [
      {
        id: 'test-brand-1',
        name: 'Test Solar Co',
        voice: 'Direct and trustworthy',
        colors: { primary: '#F59E0B' },
        profileIds: ['test-profile-1'],
        products: [
          {
            id: 'test-product-1',
            name: 'Home Battery Pack',
            description: 'Whole-home backup storage',
            product_shots: ['https://media.example.com/test-shot.png'],
          },
        ],
      },
    ],
    customerProfiles: [
      {
        id: 'test-profile-1',
        name: 'Homeowners',
        demographics: 'Ages 35-65',
        pain_points: 'Grid outages',
        goals: 'Energy independence',
      },
    ],
  }),
}));

const SAMPLE_WIZARD: ImageAdWizardData = {
  brand: {
    id: 'test-brand-1',
    name: 'Test Solar Co',
    voice: 'Direct and trustworthy',
    colors: { primary: '#F59E0B' },
  },
  product: {
    id: 'test-product-1',
    name: 'Home Battery Pack',
    description: 'Whole-home backup storage',
    product_shots: [],
  },
  profile: {
    id: 'test-profile-1',
    name: 'Homeowners',
    demographics: 'Ages 35-65',
    pain_points: 'Grid outages',
    goals: 'Energy independence',
  },
  template: {
    id: 'style-hero',
    type: 'style',
    name: 'Hero Spotlight',
    mood: 'Confident',
    lighting: 'Warm studio',
    composition: 'Centered hero',
    design_style: 'Editorial',
  },
  variationCount: 2,
  imageSizes: [
    {
      name: 'Square (Feed/Carousel)',
      width: 1080,
      height: 1080,
      aspectRatio: '1:1',
    },
  ],
  resolution: '1K',
  campaignDetails: {
    offer: 'Zero down installation',
    urgency: 'Ends Friday',
    messaging: '25-year warranty',
  },
  model: 'nano-banana-pro',
  useProductShots: false,
};

describe('creative_studio slice', () => {
  it('builds copy and image prompts from wizard selections', () => {
    const copyPrompt = buildDefaultCopyPrompt(SAMPLE_WIZARD);
    expect(copyPrompt).toContain('Home Battery Pack');
    expect(copyPrompt).toContain('Zero down installation');

    const copy: CopyVariation = {
      headline: 'Power Through Any Outage',
      body: 'Keep lights on with 25-year backup coverage.',
      cta: 'Get Quote',
    };
    const imagePrompt = buildComprehensiveImagePrompt(SAMPLE_WIZARD, copy);
    expect(imagePrompt).toContain('Test Solar Co');
    expect(imagePrompt).toContain('Power Through Any Outage');
    expect(imagePrompt).toContain('Warm studio');
  });

  it('edits copy variations and triggers field regeneration cleanly', async () => {
    const onProceed = vi.fn();
    const setPrompt = vi.fn();
    mockAuthFetch.mockResolvedValueOnce({
      ok: true,
      json: async () => ({ newValue: 'Fresh Regenerated Headline' }),
    });

    render(
      <CopyVariationsPanel
        generatedCopy={{
          variations: [
            { headline: 'Initial Headline', body: 'Initial Body', cta: 'Learn More' },
            { headline: 'Second Headline', body: 'Second Body', cta: 'Shop Now' },
          ],
        }}
        wizardData={SAMPLE_WIZARD}
        onBack={vi.fn()}
        onProceed={onProceed}
        customImagePrompt=""
        setCustomImagePrompt={setPrompt}
        authFetch={mockAuthFetch}
      />,
    );

    fireEvent.click(screen.getByRole('button', { name: 'Variation 2' }));
    expect(screen.getByDisplayValue('Second Headline')).toBeInTheDocument();

    fireEvent.click(screen.getAllByTitle('Regenerate this field')[0]);
    await waitFor(() => {
      expect(screen.getByDisplayValue('Fresh Regenerated Headline')).toBeInTheDocument();
    });

    fireEvent.click(screen.getByRole('button', { name: /Generate Image/i }));
    expect(onProceed).toHaveBeenCalledWith(
      expect.objectContaining({ headline: 'Fresh Regenerated Headline' }),
    );
  });

  it('renders generated image tiles and opens the detail modal on selection', () => {
    const images: GeneratedImageItem[] = [
      {
        id: 'test-img-1',
        adBundleId: 'test-bundle-1',
        url: 'https://media.example.com/test-square.png',
        size: 'Square (Feed/Carousel)',
        dimensions: '1080x1080',
      },
      {
        id: 'test-img-2',
        adBundleId: 'test-bundle-1',
        url: 'https://media.example.com/test-story.png',
        size: 'Story',
        dimensions: '1080x1920',
      },
    ];

    render(
      <MemoryRouter>
        <ImageGenerationGrid
          generatedImages={images}
          selectedCopy={{ headline: 'Backup Power', body: 'Reliable storage', cta: 'Get Quote' }}
          onBack={vi.fn()}
          onRestart={vi.fn()}
        />
      </MemoryRouter>,
    );

    expect(screen.getByText('Ads Generated Successfully!')).toBeInTheDocument();
    fireEvent.click(screen.getByAltText('Ad 1'));
    expect(screen.getByText('Ad Details')).toBeInTheDocument();
    expect(screen.getByText('Available Sizes:')).toBeInTheDocument();
    expect(screen.getByText('Backup Power')).toBeInTheDocument();
  });

  it('renders ImageAdsPage initial brand selection step', () => {
    render(
      <MemoryRouter>
        <ImageAdsPage />
      </MemoryRouter>,
    );

    expect(screen.getByText('Create Image Ads')).toBeInTheDocument();
    expect(screen.getByText('Test Solar Co')).toBeInTheDocument();
  });
});
