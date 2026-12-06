export interface BrandColors {
  primary: string;
  secondary: string;
  highlight: string;
}

export interface BrandProductInput {
  id?: string;
  name: string;
  description?: string | null;
  product_shots?: string[];
}

export interface CatalogProduct {
  id: string;
  brand_id: string;
  name: string;
  description: string | null;
  product_shots: string[];
  default_url?: string | null;
  created_at: string;
}

export interface CatalogProductCreateInput {
  id?: string;
  brand_id: string;
  name: string;
  description?: string | null;
  product_shots?: string[];
  default_url?: string | null;
}

export interface CatalogProductUpdateInput {
  name: string;
  description?: string | null;
  product_shots?: string[];
  default_url?: string | null;
}

export interface CatalogBrand {
  id: string;
  name: string;
  logo: string | null;
  voice: string | null;
  colors: BrandColors;
  created_at: string;
  updated_at: string;
  products: CatalogProduct[];
  profileIds: string[];
}

export interface CatalogBrandInput {
  id?: string;
  name: string;
  logo?: string | null;
  voice?: string | null;
  colors: BrandColors;
  products?: BrandProductInput[];
  profileIds?: string[];
}

export interface CustomerProfile {
  id: string;
  name: string;
  demographics: string;
  painPoints: string;
  goals: string;
  created_at: string;
}

export interface CustomerProfileInput {
  id?: string;
  name: string;
  demographics?: string;
  painPoints?: string;
  goals?: string;
}

export interface BrandSnapshot {
  id: string;
  workspace_id: string;
  name: string;
  logo: string | null;
  voice: string | null;
  colors: BrandColors;
  profileIds: string[];
}

export interface ProductSnapshot {
  id: string;
  workspace_id: string;
  brand_id: string;
  name: string;
  description: string | null;
  product_shots: string[];
  default_url: string | null;
}
