import { readyCreative } from './creatives';
import { deliveryRequest, prepareQueueMedia } from './delivery';
import {
    createFacebookCampaign,
    createFacebookAdSet,
    facebookRequest,
} from './facebookApi';
import { validateLeadRouterSelection } from './leadrouter';
import { isMultiGroupMode, resolveAdGroups } from './campaignWizard';

const activeAccounts = new Set();
const DEFINITE_NON_WRITE_STATUSES = new Set([400, 401, 403, 404, 422, 429]);

export async function publishCampaign(state, onCheckpoint, onStatus, nativeApi = null) {
    const key = `breadwinner-publish:${state.selectedAdAccount.id}`;
    const run = async () => {
        if (activeAccounts.has(key))
            throw new Error('A publication for this account is already running.');
        activeAccounts.add(key);
        try {
            return await publish(state, onCheckpoint, onStatus, nativeApi);
        } finally {
            activeAccounts.delete(key);
        }
    };
    if (!navigator.locks) return run();
    return navigator.locks.request(key, { ifAvailable: true }, (lock) => {
        if (!lock)
            throw new Error('A publication for this account is already running in another tab.');
        return run();
    });
}

async function publish(state, onCheckpoint, onStatus, nativeApi) {
    if (state.leadRouter) {
        if (!nativeApi)
            throw new Error(
                'LeadRouter validation is unavailable. Reload this page before publishing.',
            );
        await validateLeadRouterSelection(nativeApi, state.leadRouter);
    }
    const accountId = state.selectedAdAccount.id;
    const multiGroup = isMultiGroupMode(state.creativeData, state.adsetData);
    const resolvedGroups = multiGroup ? resolveAdGroups(state) : [];
    const groupsById = new Map(resolvedGroups.map((group) => [group.id, group]));
    const progress = structuredClone(state.publishProgress || { ads: {} });
    progress.campaignLocalId ||= state.campaignData.id || crypto.randomUUID();
    if (!multiGroup) {
        progress.adsetLocalId ||= state.adsetData.id || crypto.randomUUID();
    } else {
        progress.adsets ||= {};
    }
    const campaign = {
        ...state.campaignData,
        id: progress.campaignLocalId,
        status: state.campaignData.isExisting ? state.campaignData.status : 'PAUSED',
    };
    const adset = {
        ...state.adsetData,
        id: progress.adsetLocalId,
        status: state.adsetData.isExisting ? state.adsetData.status : 'PAUSED',
    };
    if (progress.uncertain)
        throw new Error(
            'A previous Facebook request has an unknown outcome. Check the recorded operation in Ads Manager before starting another publication.',
        );
    const findMediaForAd = (ad) => {
        if (multiGroup) {
            const group = groupsById.get(ad.adGroupId);
            return group?.creatives?.find((creative) => creative.id === ad.creativeId);
        }
        return state.creativeData.creatives.find((creative) => creative.id === ad.creativeId);
    };
    const preparedCreatives = new Map();
    for (const ad of state.adsData) {
        const item = progress.ads[ad.id] || {};
        if (item.saved || item.jobId || item.adId || item.submission) continue;
        if (multiGroup && !groupsById.has(ad.adGroupId))
            throw new Error('Each ad must belong to a valid ad group before publishing.');
        if (preparedCreatives.has(ad.creativeId)) continue;
        const media = findMediaForAd(ad);
        if (!media) throw new Error('Select creative for every ad before publishing.');
        onStatus('Checking creative metadata…');
        preparedCreatives.set(ad.creativeId, await readyCreative(media));
    }
    const checkpoint = async () => {
        await onCheckpoint(structuredClone(progress));
    };
    const remote = async (operation, create, record) => {
        onStatus(operation);
        // Persist intent before writing so a reload cannot silently repeat a request.
        progress.uncertain = operation;
        await checkpoint();
        let result;
        try {
            result = await create();
        } catch (error) {
            if (
                DEFINITE_NON_WRITE_STATUSES.has(error?.status) &&
                error?.code !== 'WRITE_NEEDS_RECONCILIATION'
            ) {
                progress.uncertain = null;
                await checkpoint();
            }
            throw error;
        }
        record(result);
        progress.uncertain = null;
        await checkpoint();
    };
    if (!progress.campaignId) {
        if (campaign.isExisting) progress.campaignId = campaign.fbCampaignId;
        else
            await remote(
                'Create campaign',
                () => createFacebookCampaign(campaign, accountId),
                (id) => {
                    progress.campaignId = id;
                },
            );
    }
    if (!progress.campaignSaved) {
        onStatus('Saving campaign record…');
        await facebookRequest('/campaigns/save', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                ...campaign,
                fbCampaignId: progress.campaignId,
                ...(state.selectedAdAccount?.currency
                    ? { currency: state.selectedAdAccount.currency }
                    : {}),
            }),
        });
        progress.campaignSaved = true;
        await checkpoint();
    }
    {
        // The association is idempotent and completes before the next Meta write.
        const nativeSelectionId = state.leadRouter
            ? `${state.leadRouter.connectionId}:${state.leadRouter.campaign.id}`
            : null;
        if (state.leadRouter && progress.leadRouterSaved !== nativeSelectionId) {
            await nativeApi(`/leadrouter/defaults/campaign/${encodeURIComponent(campaign.id)}`, {
                method: 'PUT',
                body: JSON.stringify({
                    campaignId: state.leadRouter.campaign.id,
                    connectionId: state.leadRouter.connectionId,
                }),
            });
            progress.leadRouterSaved = nativeSelectionId;
            await checkpoint();
        }
        if (!state.leadRouter && progress.leadRouterSaved && nativeApi) {
            await nativeApi(`/leadrouter/defaults/campaign/${encodeURIComponent(campaign.id)}`, {
                method: 'DELETE',
            });
            progress.leadRouterSaved = null;
            await checkpoint();
        }
    }
    if (multiGroup) {
        const activeGroupIds = new Set(state.adsData.map((ad) => ad.adGroupId));
        const activeGroups = resolvedGroups.filter((group) => activeGroupIds.has(group.id));
        const adsetIds = [];
        for (const [groupIndex, group] of activeGroups.entries()) {
            const adsetProgress = (progress.adsets[group.id] ||= {
                localId: group.id,
                name: group.name,
            });
            const groupAdset = {
                ...state.adsetData,
                id: group.id,
                name: group.name,
                dailyBudget: group.dailyBudget || state.adsetData.dailyBudget,
                isExisting: false,
                fbAdsetId: null,
                status: 'PAUSED',
            };
            if (!adsetProgress.adsetId) {
                await remote(
                    `Create ad set ${groupIndex + 1} of ${activeGroups.length}: ${group.name}`,
                    () =>
                        createFacebookAdSet(
                            {
                                ...groupAdset,
                                objective: campaign.objective,
                                ...(campaign.budgetType === 'CBO'
                                    ? {
                                          bidStrategy: campaign.bidStrategy,
                                          bidAmount: campaign.bidAmount,
                                      }
                                    : {}),
                            },
                            progress.campaignId,
                            accountId,
                            campaign.budgetType,
                        ),
                    (id) => {
                        adsetProgress.adsetId = id;
                    },
                );
            }
            if (!adsetProgress.adsetSaved) {
                onStatus(`Saving ad set ${groupIndex + 1} of ${activeGroups.length}…`);
                await facebookRequest('/adsets/save', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        ...groupAdset,
                        campaignId: campaign.id,
                        fbAdsetId: adsetProgress.adsetId,
                        ...(state.selectedAdAccount?.currency
                            ? { currency: state.selectedAdAccount.currency }
                            : {}),
                    }),
                });
                adsetProgress.adsetSaved = true;
                await checkpoint();
            }
            adsetIds.push(adsetProgress.adsetId);
        }
        progress.adsetIds = adsetIds;
        progress.adsetId = adsetIds[0] || null;
    } else {
        if (!progress.adsetId) {
            if (adset.isExisting) progress.adsetId = adset.fbAdsetId;
            else
                await remote(
                    'Create ad set',
                    () =>
                        createFacebookAdSet(
                            {
                                ...adset,
                                objective: campaign.objective,
                                ...(campaign.budgetType === 'CBO'
                                    ? {
                                          bidStrategy: campaign.bidStrategy,
                                          bidAmount: campaign.bidAmount,
                                      }
                                    : {}),
                            },
                            progress.campaignId,
                            accountId,
                            campaign.budgetType,
                        ),
                    (id) => {
                        progress.adsetId = id;
                    },
                );
        }
        if (!progress.adsetSaved) {
            onStatus('Saving ad set record…');
            await facebookRequest('/adsets/save', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    ...adset,
                    campaignId: campaign.id,
                    fbAdsetId: progress.adsetId,
                    ...(state.selectedAdAccount?.currency
                        ? { currency: state.selectedAdAccount.currency }
                        : {}),
                }),
            });
            progress.adsetSaved = true;
            await checkpoint();
        }
    }
    for (const [index, ad] of state.adsData.entries()) {
        const item = (progress.ads[ad.id] ||= {});
        const group = multiGroup ? groupsById.get(ad.adGroupId) : null;
        const localAdsetId = multiGroup ? group.id : adset.id;
        const media = preparedCreatives.get(ad.creativeId) || findMediaForAd(ad);
        const isVideo = media.mediaType === 'video';
        const bodiesSource = multiGroup ? group.bodies : state.creativeData.bodies;
        const headlinesSource = multiGroup ? group.headlines : state.creativeData.headlines;
        const descriptionValue = multiGroup
            ? group.description || ''
            : state.creativeData.description || '';
        const creative = {
            ...state.creativeData,
            creativeName: ad.name,
            bodies: [bodiesSource[ad.bodyIndex]],
            headlines: [headlinesSource[ad.headlineIndex]],
            description: descriptionValue,
        };
        if (item.saved || item.jobId) continue;
        if (item.adId) {
            await facebookRequest('/ads/save', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    id: ad.id,
                    adsetId: localAdsetId,
                    name: ad.name,
                    creativeName: creative.creativeName,
                    mediaType: isVideo ? 'video' : 'image',
                    imageUrl: media.imageUrl || null,
                    videoUrl: media.videoUrl || null,
                    videoId: item.video?.video_id || null,
                    thumbnailUrl: item.video?.thumbnails?.[0] || null,
                    bodies: creative.bodies,
                    headlines: creative.headlines,
                    description: creative.description,
                    cta: creative.cta,
                    websiteUrl: creative.websiteUrl,
                    status: 'PAUSED',
                    fbAdId: item.adId,
                    fbCreativeId: item.creativeId,
                }),
            });
            item.saved = true;
            await checkpoint();
            continue;
        }
        if (!item.submission) {
            onStatus(`Preparing media for ad ${index + 1} of ${state.adsData.length}…`);
            const mediaUrl = await prepareQueueMedia(media);
            item.submission = {
                request_key: ad.id,
                account_id: accountId,
                name: ad.name,
                local_adset_id: localAdsetId,
                page_id: creative.pageId,
                media_url: mediaUrl,
                media_type: isVideo ? 'video' : 'image',
                thumbnail_url: media.thumbnailUrl || item.video?.thumbnails?.[0] || null,
                primary_text: creative.bodies[0],
                headline: creative.headlines[0],
                description: creative.description || '',
                website_url: creative.websiteUrl,
                cta: creative.cta || 'LEARN_MORE',
                status: 'PAUSED',
                instagram_user_id: creative.instagramId || null,
                url_tags: creative.urlParameters || '',
                generated_ad_id: media.generatedAdId || null,
                creative_asset_id: media.creativeAssetId,
                resume_creative_id: item.creativeId || null,
            };
            await checkpoint();
        }
        onStatus(`Queueing ad ${index + 1} of ${state.adsData.length}…`);
        const job = await deliveryRequest('/launches', { method: 'POST', body: item.submission });
        item.jobId = job.id;
        await checkpoint();
    }
    progress.queued = true;
    progress.complete = true;
    await checkpoint();
    return progress;
}
