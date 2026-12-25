import type { PaginatedResponse, PaginationMeta } from '@adstudio/contracts';

export type { PaginatedResponse, PaginationMeta };

export type ConnectionPlatform = 'meta' | 'google-ads' | 'tiktok-ads' | 'leadrouter';

export type ConnectionHealthState =
  | 'connected'
  | 'disconnected'
  | 'expired'
  | 'selection_required'
  | 'unavailable';

export type LeadRouterAccountType = 'partner' | 'organization';
export type LeadRouterResourceType = 'brand' | 'product' | 'campaign';

export interface WorkspaceRequestOptions {
  workspaceId?: string;
  headers?: Record<string, string>;
  signal?: AbortSignal;
}

export interface GoogleAdsDisconnectedStatus {
  connected: false;
}

export interface GoogleAdsConnectedStatus {
  connected: true;
  customer_id: string;
  account_name: string | null;
  connected_at: string | null;
}

export type GoogleAdsConnectionStatus =
  | GoogleAdsDisconnectedStatus
  | GoogleAdsConnectedStatus;

export interface GoogleAdsAccountOption {
  customer_id: string;
  account_name: string | null;
  selected: boolean;
}

export interface GoogleAdsAccountListResponse {
  connections: GoogleAdsAccountOption[];
}

export interface TikTokAdsDisconnectedStatus {
  connected: false;
}

export interface TikTokAdsConnectedStatus {
  connected: true;
  advertiser_id: string;
  account_name: string | null;
  connected_at: string | null;
}

export type TikTokAdsConnectionStatus =
  | TikTokAdsDisconnectedStatus
  | TikTokAdsConnectedStatus;

export interface TikTokAdsAccountOption {
  advertiser_id: string;
  account_name: string | null;
  selected: boolean;
}

export interface TikTokAdsAccountListResponse {
  connections: TikTokAdsAccountOption[];
}

export interface OAuthStartResponse {
  oauth_url: string;
}

export interface DisconnectResponse {
  message: string;
}

export interface LeadRouterConnectionInput {
  apiKey: string;
  accountType?: LeadRouterAccountType;
}

export interface LeadRouterConnectionMetadata {
  id: string;
  accountType: LeadRouterAccountType;
  accountName: string;
  partnerId: string | null;
  createdAt: string;
}

export interface LeadRouterConnectionEnvelope {
  data: LeadRouterConnectionMetadata | null;
}

export interface LeadRouterCampaign {
  id: string;
  name: string;
  offerName: string | null;
  status: string;
  leadCount: number;
}

export interface LeadRouterDefaultInput {
  campaignId: string;
  connectionId: string;
}

export interface LeadRouterDefaultMetadata {
  connectionId: string;
  resourceType: LeadRouterResourceType;
  resourceId: string;
  campaign: LeadRouterCampaign;
  updatedAt: string;
}

export interface LeadRouterDefaultEnvelope {
  data: LeadRouterDefaultMetadata | null;
}
