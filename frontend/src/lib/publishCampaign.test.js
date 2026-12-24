import { readyCreative } from './creatives';
vi.mock('./creatives', () => ({ readyCreative: vi.fn() }));
import { beforeEach, expect, it, vi } from 'vitest';
import { publishCampaign } from './publishCampaign';
import { deliveryRequest, prepareQueueMedia } from './delivery';
import { createFacebookAd, createFacebookAdSet, createFacebookCampaign, createFacebookCreative, facebookRequest } from './facebookApi';
vi.mock('./delivery', () => ({ deliveryRequest: vi.fn(), prepareQueueMedia: vi.fn() }));
vi.mock('./facebookApi', () => ({ createFacebookCampaign: vi.fn(), createFacebookAdSet: vi.fn(), createFacebookAd: vi.fn(), createFacebookCreative: vi.fn(), uploadImageToFacebook: vi.fn(), uploadVideoToFacebook: vi.fn(), facebookRequest: vi.fn() }));
const draft = () => ({
 selectedAdAccount: {id: 'act_123'}, campaignData: {id: 'test-campaign'}, adsetData: {id: 'test-adset'},
 creativeData: { pageId: '123', instagramId: '456', websiteUrl: 'https://example.com/', urlParameters: 'utm_source=test', cta: 'LEARN_MORE', bodies: ['test-body'], headlines: ['test-headline'], creatives: [{ id: 'test-image', imageUrl: 'https://example.com/test.png', mediaType: 'image'}]},
 adsData: [{ id: 'test-ad', creativeId: 'test-image', bodyIndex: 0, headlineIndex: 0, name: 'test-ad'}],
 publishProgress: { campaignId: '123', adsetId: '456', campaignSaved: true, adsetSaved: true, ads: {} },
});
beforeEach(() => { vi.clearAllMocks(); readyCreative.mockImplementation(async creative => ({ ...creative, creativeAssetId: 'test-asset', queueMediaUrl: 'https://example.com/test.png' })); prepareQueueMedia.mockResolvedValue('https://example.com/test.png'); deliveryRequest.mockResolvedValue({id: 'test-job', status: 'queued'}); });
it('queues the reviewed paused ad with its exact copy, identity and tracking', async () => {
 const checkpoint = vi.fn();
 await publishCampaign(draft(), checkpoint, vi.fn());
 expect(deliveryRequest).toHaveBeenCalledWith('/launches', { method: 'POST', body: expect.objectContaining({request_key: 'test-ad', status: 'PAUSED', primary_text: 'test-body', headline: 'test-headline', instagram_user_id: '456', url_tags: 'utm_source=test', local_adset_id: 'test-adset'})});
 expect(createFacebookAd).not.toHaveBeenCalled(); expect(createFacebookCreative).not.toHaveBeenCalled(); expect(facebookRequest).not.toHaveBeenCalled();
 expect(checkpoint).toHaveBeenLastCalledWith(expect.objectContaining({complete: true, queued: true, ads: {'test-ad': expect.objectContaining({jobId: 'test-job'})}}));
});
it('persists the submission before sending and retries the same request after a lost response', async () => {
 const state = draft(); const checkpoint = vi.fn(progress => { state.publishProgress = progress; });
 deliveryRequest.mockRejectedValueOnce(new Error('test-lost-response'));
 await expect(publishCampaign(state, checkpoint, vi.fn())).rejects.toThrow('test-lost-response');
 expect(state.publishProgress.complete).not.toBe(true); expect(state.publishProgress.uncertain).toBeUndefined();
 const first = deliveryRequest.mock.calls[0][1].body;
 await publishCampaign(state, checkpoint, vi.fn());
 expect(deliveryRequest.mock.calls[1][1].body).toEqual(first);
 expect(prepareQueueMedia).toHaveBeenCalledTimes(1);
});

it('preflights metadata before creating any campaign or ad set', async () => {
 const state = draft(); state.publishProgress = null;
 readyCreative.mockRejectedValueOnce(new Error('test-analysis-failed'));
 await expect(publishCampaign(state, vi.fn(), vi.fn())).rejects.toThrow('test-analysis-failed');
 expect(facebookRequest).not.toHaveBeenCalled();
 expect(deliveryRequest).not.toHaveBeenCalled();
});
it('includes saved creative identity in the durable submission', async () => {
 await publishCampaign(draft(), vi.fn(), vi.fn());
 expect(deliveryRequest).toHaveBeenCalledWith('/launches', expect.objectContaining({body: expect.objectContaining({creative_asset_id:'test-asset'})}));
});
it('resumes an already queued checkpoint without reanalyzing the asset', async () => {
 const state = draft(); state.publishProgress.ads['test-ad'] = {jobId:'test-job'};
 await publishCampaign(state, vi.fn(), vi.fn());
 expect(readyCreative).not.toHaveBeenCalled(); expect(deliveryRequest).not.toHaveBeenCalled();
});

it('creates multiple ad sets and queues ads with each group copy and budget override', async () => {
 createFacebookCampaign.mockResolvedValueOnce('fb-camp-1');
 createFacebookAdSet.mockResolvedValueOnce('fb-adset-1').mockResolvedValueOnce('fb-adset-2');
 facebookRequest.mockResolvedValue({ ok: true });
 const state = {
  selectedAdAccount: { id: 'act_123' },
  campaignData: { id: 'camp-1', name: 'Multi Campaign', objective: 'OUTCOME_SALES', budgetType: 'ABO', isExisting: false },
  adsetData: { id: 'base-adset', name: 'Base', dailyBudget: '50', isExisting: false },
  creativeData: {
   groupMode: 'manual',
   pageId: '123',
   instagramId: '456',
   websiteUrl: 'https://example.com/',
   urlParameters: 'utm_source=test',
   cta: 'LEARN_MORE',
   adGroups: [
    {
     id: 'group-1',
     name: 'Group One',
     dailyBudget: '',
     creatives: [{ id: 'c1', imageUrl: 'https://example.com/1.png', mediaType: 'image' }],
     bodies: ['Body One'],
     headlines: ['Headline One'],
     description: 'Desc One',
    },
    {
     id: 'group-2',
     name: 'Group Two',
     dailyBudget: '75',
     creatives: [{ id: 'c2', imageUrl: 'https://example.com/2.png', mediaType: 'image' }],
     bodies: ['Body Two'],
     headlines: ['Headline Two'],
     description: 'Desc Two',
    },
    {
     id: 'group-empty',
     name: 'Removed Group',
     dailyBudget: '',
     creatives: [],
     bodies: ['Unused'],
     headlines: ['Unused'],
     description: '',
    },
   ],
  },
  adsData: [
   { id: 'ad-1', adGroupId: 'group-1', creativeId: 'c1', bodyIndex: 0, headlineIndex: 0, name: 'Ad 1' },
   { id: 'ad-2', adGroupId: 'group-2', creativeId: 'c2', bodyIndex: 0, headlineIndex: 0, name: 'Ad 2' },
  ],
  publishProgress: null,
 };
 const checkpoints = [];
 const progress = await publishCampaign(state, (p) => checkpoints.push(p), vi.fn());
 expect(createFacebookCampaign).toHaveBeenCalledTimes(1);
 expect(createFacebookAdSet).toHaveBeenCalledTimes(2);
 expect(createFacebookAdSet.mock.calls[0][0]).toMatchObject({ id: 'group-1', name: 'Group One', dailyBudget: '50' });
 expect(createFacebookAdSet.mock.calls[1][0]).toMatchObject({ id: 'group-2', name: 'Group Two', dailyBudget: '75' });
 expect(deliveryRequest).toHaveBeenCalledTimes(2);
 expect(deliveryRequest.mock.calls[0][1].body).toMatchObject({
  request_key: 'ad-1',
  local_adset_id: 'group-1',
  headline: 'Headline One',
  primary_text: 'Body One',
  description: 'Desc One',
 });
 expect(deliveryRequest.mock.calls[1][1].body).toMatchObject({
  request_key: 'ad-2',
  local_adset_id: 'group-2',
  headline: 'Headline Two',
  primary_text: 'Body Two',
  description: 'Desc Two',
 });
 expect(progress.adsetIds).toEqual(['fb-adset-1', 'fb-adset-2']);
 expect(progress.complete).toBe(true);
});

it('clears uncertain lock on definite 400/429 rejection so draft can be retried', async () => {
 const state = draft();
 state.publishProgress = null;
 const onCheckpoint = vi.fn((progress) => {
  state.publishProgress = progress;
 });
 const busyError = new Error('Facebook request budget is busy');
 busyError.status = 429;
 busyError.code = 'REQUEST_BUDGET_BUSY';
 createFacebookCampaign.mockRejectedValueOnce(busyError);

 await expect(publishCampaign(state, onCheckpoint, vi.fn())).rejects.toThrow(
  'Facebook request budget is busy',
 );
 expect(state.publishProgress.uncertain).toBeNull();

 createFacebookCampaign.mockResolvedValueOnce('fb-camp-recovered');
 createFacebookAdSet.mockResolvedValueOnce('fb-adset-recovered');
 facebookRequest.mockResolvedValue({ ok: true });
 await publishCampaign(state, onCheckpoint, vi.fn());
 expect(state.publishProgress.complete).toBe(true);
});

it('keeps uncertain lock on 500 or reconciliation conflict errors', async () => {
 const state = draft();
 state.publishProgress = null;
 const onCheckpoint = vi.fn((progress) => {
  state.publishProgress = progress;
 });
 const serverError = new Error('Server failure');
 serverError.status = 500;
 createFacebookCampaign.mockRejectedValueOnce(serverError);

 await expect(publishCampaign(state, onCheckpoint, vi.fn())).rejects.toThrow('Server failure');
 expect(state.publishProgress.uncertain).toBe('Create campaign');
});
