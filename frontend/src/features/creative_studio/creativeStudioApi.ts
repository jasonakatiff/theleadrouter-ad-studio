import type { PaginatedResponse } from '@adstudio/contracts';
import { ApiRequestError, apiFetch } from '@adstudio/ui';
import type {
  AuthFetchFn,
  CampaignDetails,
  CopyFieldName,
  CopyVariation,
  CreativeAssetSummary,
  GeneratedCopyPayload,
  GeneratedImageItem,
  ImageAdWizardData,
  ImageSizeOption,
} from './types';

export const API_URL = import.meta.env.VITE_API_URL || 'http://localhost:8000/api/v1';

export const DEFAULT_CAMPAIGN_DETAILS: CampaignDetails = {
  offer: '',
  urgency: '',
  messaging: '',
};

export const IMAGE_SIZE_OPTIONS: ImageSizeOption[] = [
  {
    name: 'Square (Feed/Carousel)',
    width: 1080,
    height: 1080,
    aspectRatio: '1:1',
    description: 'Perfect for Facebook Feed and Carousel ads',
    icon: '⬜',
    required: true,
  },
  {
    name: 'Vertical (Feed)',
    width: 1080,
    height: 1350,
    aspectRatio: '4:5',
    description: 'Optimized for mobile Facebook Feed',
    icon: '📱',
    required: false,
  },
  {
    name: 'Story',
    width: 1080,
    height: 1920,
    aspectRatio: '9:16',
    description: 'Full-screen Facebook and Instagram Stories',
    icon: '📲',
    required: false,
  },
];

async function parseAuthResponse<T>(
  response: Response,
  fallbackMessage: string,
): Promise<T> {
  if (!response.ok) {
    let message = fallbackMessage;
    try {
      const payload = (await response.json()) as {
        error?: { message?: string };
        detail?: string;
      };
      if (payload.error?.message) {
        message = payload.error.message;
      } else if (typeof payload.detail === 'string' && payload.detail.length > 0) {
        message = payload.detail;
      }
    } catch {
      message = fallbackMessage;
    }
    throw new ApiRequestError(message, response.status);
  }
  return (await response.json()) as T;
}

export function buildDefaultCopyPrompt(wizardData: ImageAdWizardData): string {
  const count = wizardData.variationCount || 3;
  const descriptionLine = wizardData.product?.description
    ? `Description: ${wizardData.product.description}`
    : '';
  const urgencyLine = wizardData.campaignDetails.urgency
    ? `- Urgency: ${wizardData.campaignDetails.urgency}`
    : '';
  const painPoints =
    wizardData.profile?.painPoints ||
    wizardData.profile?.pain_points ||
    'Common challenges';

  return `You are an expert ad copywriter. Generate ${count} variations of ad copy for a Facebook and Instagram ad campaign.

BRAND VOICE: ${wizardData.brand?.voice || 'Professional and friendly'}

PRODUCT: ${wizardData.product?.name || ''}
${descriptionLine}

TARGET AUDIENCE:
- Demographics: ${wizardData.profile?.demographics || 'General audience'}
- Pain Points: ${painPoints}
- Goals: ${wizardData.profile?.goals || 'Desired outcomes'}

CAMPAIGN DETAILS:
- Offer: ${wizardData.campaignDetails.offer}
${urgencyLine}
- Key Messaging: ${wizardData.campaignDetails.messaging}

BODY COPY STYLES (vary across variations):
1. BULLET POINTS WITH EMOJIS: Use 2-4 concise benefit bullets with leading icons.
2. EMOTIONAL STORYTELLING: Narrative copy between 150 and 200 characters that builds urgency.

INSTRUCTIONS:
Generate ${count} distinct variations. Mix both body copy styles across variations:
1. Match the brand voice consistently
2. Address the audience pain points and goals
3. Incorporate the campaign offer and key messaging
4. Keep headlines under 40 characters
5. Keep bullet-point body copy under 125 characters
6. Keep storytelling body copy under 200 characters
7. Keep CTAs under 20 characters

Return ONLY valid JSON in this exact format:
{
  "variations": [
    {
      "headline": "Short, punchy headline",
      "body": "Compelling body copy",
      "cta": "Action CTA"
    }
  ]
}`;
}

export function buildComprehensiveImagePrompt(
  wizardData: ImageAdWizardData,
  currentCopy?: CopyVariation | null,
): string {
  const productName = wizardData.product?.name || 'Product';
  const productDesc = wizardData.product?.description || '';
  const brandName = wizardData.brand?.name || '';
  const brandVoice = wizardData.brand?.voice || 'Professional';
  const brandColor = wizardData.brand?.colors?.primary || '';

  const mood = wizardData.template?.mood || 'Engaging';
  const lighting = wizardData.template?.lighting || 'Professional lighting';
  const composition = wizardData.template?.composition || 'Balanced';
  const designStyle = wizardData.template?.design_style || 'Modern';

  const sections: string[] = [];
  const subjectSection: string[] = [];
  const userAngle = wizardData.campaignDetails?.angle;

  if (userAngle) {
    subjectSection.push(`**Subject Matter:** ${userAngle}`);
  } else if (wizardData.template) {
    const tpl = wizardData.template;
    const details: string[] = [];
    if (tpl.subject_matter) details.push(tpl.subject_matter);
    if (tpl.subject) details.push(tpl.subject);
    if (tpl.topHalf && tpl.bottomHalf) {
      details.push(`Top: ${tpl.topHalf}, Bottom: ${tpl.bottomHalf}`);
    }
    if (tpl.leftSide && tpl.rightSide) {
      details.push(`Left: ${tpl.leftSide}, Right: ${tpl.rightSide}`);
    }
    if (tpl.visualLayout) details.push(`Layout: ${tpl.visualLayout}`);
    if (details.length > 0) {
      subjectSection.push(`**Subject Matter:** ${details.join('. ')}`);
    }

    const visualElements: string[] = [];
    if (tpl.visual_elements) {
      const elements =
        typeof tpl.visual_elements === 'string'
          ? tpl.visual_elements
          : Array.isArray(tpl.visual_elements)
            ? tpl.visual_elements.join(', ')
            : JSON.stringify(tpl.visual_elements);
      visualElements.push(elements);
    }
    if (tpl.visualAnchors) {
      visualElements.push(
        Array.isArray(tpl.visualAnchors)
          ? tpl.visualAnchors.join(', ')
          : tpl.visualAnchors,
      );
    }
    if (tpl.overlays) {
      visualElements.push(
        `Overlays: ${Array.isArray(tpl.overlays) ? tpl.overlays.join(', ') : tpl.overlays}`,
      );
    }
    if (visualElements.length > 0) {
      subjectSection.push(`**Visual Elements:** ${visualElements.join('. ')}`);
    }
    if (tpl.id === 'iphone-note') {
      subjectSection.push(
        '**Constraint:** KEEP TEXT SHORT. Maximum 15 words total. Use short, punchy bullet points for legibility.',
      );
    }
  }

  if (composition) subjectSection.push(`**Composition:** ${composition}`);
  if (subjectSection.length > 0) sections.push(subjectSection.join('\n'));

  const productBrandSection = [
    `**Product:** ${productName}${productDesc ? ` - ${productDesc}` : ''}`,
    `**Brand:** ${brandName ? `${brandName} (${brandVoice})` : brandVoice}`,
  ];
  if (brandColor) productBrandSection.push(`**Primary Color:** ${brandColor}`);
  sections.push(productBrandSection.join('\n'));

  if (currentCopy?.headline) {
    if (wizardData.template?.id === 'iphone-note') {
      const truncated = currentCopy.headline.split(' ').slice(0, 10).join(' ');
      sections.push(
        `**Context:** Visual representation of a handwritten note based on: "${truncated}".\n**IMPORTANT:** SUMMARIZE text to under 10 words for legibility.`,
      );
    } else {
      sections.push(`**Context:** Visual representation of "${currentCopy.headline}"`);
    }
  }

  sections.push(
    `**Art Direction:**\nMood: ${mood}\nLighting: ${lighting}\nStyle: ${designStyle}`,
  );
  sections.push(
    '**Quality:** High quality, photorealistic, 4k, advertising standard',
  );

  return sections.join('\n\n');
}

export async function generateAdCopy(
  wizardData: ImageAdWizardData,
  authFetch?: AuthFetchFn,
  customPrompt?: string,
): Promise<GeneratedCopyPayload> {
  const url = `${API_URL}/copy-generation/generate`;
  const body = JSON.stringify({
    ...wizardData,
    ...(customPrompt ? { customPrompt } : {}),
  });
  const init: RequestInit = {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body,
  };
  if (authFetch) {
    const response = await authFetch(url, init);
    return parseAuthResponse<GeneratedCopyPayload>(
      response,
      'Copy generation failed. Check your connections in Settings.',
    );
  }
  return apiFetch<GeneratedCopyPayload>(url, init);
}

export async function regenerateCopyField(
  params: {
    field: CopyFieldName;
    currentValue: string;
    wizardData: ImageAdWizardData;
  },
  authFetch?: AuthFetchFn,
): Promise<{ newValue: string }> {
  const url = `${API_URL}/copy-generation/regenerate-field`;
  const init: RequestInit = {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      field: params.field,
      currentValue: params.currentValue,
      brand: params.wizardData.brand,
      product: params.wizardData.product,
      profile: params.wizardData.profile,
      template: params.wizardData.template,
      campaignDetails: params.wizardData.campaignDetails,
    }),
  };
  if (authFetch) {
    const response = await authFetch(url, init);
    return parseAuthResponse<{ newValue: string }>(
      response,
      'Field regeneration failed.',
    );
  }
  return apiFetch<{ newValue: string }>(url, init);
}

export async function generateAdImages(
  params: {
    wizardData: ImageAdWizardData;
    copy: CopyVariation;
    customPrompt: string;
  },
  authFetch?: AuthFetchFn,
): Promise<{ images: GeneratedImageItem[] }> {
  const { wizardData, copy, customPrompt } = params;
  const url = `${API_URL}/generated-ads/generate-image`;
  const init: RequestInit = {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      template: wizardData.template,
      brand: wizardData.brand,
      product: wizardData.product,
      copy,
      count: wizardData.variationCount,
      imageSizes: wizardData.imageSizes,
      resolution: wizardData.resolution,
      model: wizardData.model,
      productShots: wizardData.useProductShots
        ? wizardData.product?.product_shots ?? []
        : [],
      useProductImage: wizardData.useProductShots,
      customPrompt,
    }),
  };
  if (authFetch) {
    const response = await authFetch(url, init);
    return parseAuthResponse<{ images: GeneratedImageItem[] }>(
      response,
      'Image generation failed. Check your connections in Settings.',
    );
  }
  return apiFetch<{ images: GeneratedImageItem[] }>(url, init);
}

export async function fetchCreativeAssets(
  workspaceId?: string,
  init?: RequestInit,
): Promise<PaginatedResponse<CreativeAssetSummary>> {
  const headers = new Headers(init?.headers);
  if (workspaceId) {
    headers.set('X-Workspace-ID', workspaceId);
  }
  return apiFetch<PaginatedResponse<CreativeAssetSummary>>(
    `${API_URL}/creatives`,
    { ...init, headers },
  );
}
