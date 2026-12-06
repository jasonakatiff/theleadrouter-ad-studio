export interface BrandColors {
  primary?: string;
  secondary?: string;
  highlight?: string;
}

export interface ProductOption {
  id: string;
  name: string;
  description?: string | null;
  product_shots?: string[];
  default_url?: string | null;
}

export interface BrandOption {
  id: string;
  name: string;
  voice?: string | null;
  colors?: BrandColors | null;
  profileIds?: string[];
  products?: ProductOption[];
}

export interface CustomerProfileOption {
  id: string;
  name: string;
  demographics?: string | null;
  painPoints?: string | null;
  pain_points?: string | null;
  goals?: string | null;
}

export interface TemplateSelection {
  id?: string;
  type?: 'style' | 'template';
  name?: string;
  template_category?: string | null;
  mood?: string | null;
  lighting?: string | null;
  composition?: string | null;
  design_style?: string | null;
  subject_matter?: string | null;
  subject?: string | null;
  topHalf?: string | null;
  bottomHalf?: string | null;
  leftSide?: string | null;
  rightSide?: string | null;
  visualLayout?: string | null;
  visual_elements?: unknown;
  visualAnchors?: string[] | string | null;
  overlays?: string[] | string | null;
}

export interface ImageSizeOption {
  name: string;
  width: number;
  height: number;
  aspectRatio: string;
  description?: string;
  icon?: string;
  required?: boolean;
}

export type ImageResolution = '1K' | '2K' | '4K';
export type ImageModelId = 'nano-banana-pro' | 'imagen4';

export interface CampaignDetails {
  offer: string;
  urgency: string;
  messaging: string;
  angle?: string;
}

export interface ImageAdWizardData {
  brand: BrandOption | null;
  product: ProductOption | null;
  profile: CustomerProfileOption | null;
  template: TemplateSelection | null;
  variationCount: number;
  imageSizes: ImageSizeOption[];
  resolution: ImageResolution;
  campaignDetails: CampaignDetails;
  model: ImageModelId;
  useProductShots: boolean;
}

export type CopyFieldName = 'headline' | 'body' | 'cta';

export interface CopyVariation {
  headline: string;
  body: string;
  cta: string;
}

export interface GeneratedCopyPayload {
  variations: CopyVariation[];
}

export interface GeneratedImageItem {
  id: string;
  adBundleId: string;
  url: string;
  size: string;
  dimensions: string;
  prompt?: string;
}

export interface CreativeAssetSummary {
  id: string;
  name: string;
  source_type: 'system_generated' | 'external_upload';
  media_url: string;
  media_type: 'image' | 'video';
  analysis_status: 'pending' | 'ready' | 'failed';
  metadata_revision: number;
}

export type AuthFetchFn = (url: string, init?: RequestInit) => Promise<Response>;
