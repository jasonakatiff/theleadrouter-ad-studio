import { moneyToMinor, minorToMoney } from './money';
import { accountTimeToUtc } from './accountTime';

export const OBJECTIVES = {
    OUTCOME_SALES: {
        label: 'Sales',
        goals: ['OFFSITE_CONVERSIONS', 'LINK_CLICKS'],
        events: ['PURCHASE', 'ADD_TO_CART', 'INITIATE_CHECKOUT', 'ADD_PAYMENT_INFO', 'SUBSCRIBE'],
    },
    OUTCOME_LEADS: {
        label: 'Leads',
        goals: ['OFFSITE_CONVERSIONS'],
        events: ['LEAD', 'COMPLETE_REGISTRATION', 'CONTACT'],
    },
    OUTCOME_TRAFFIC: {
        label: 'Traffic',
        goals: ['LINK_CLICKS', 'LANDING_PAGE_VIEWS', 'IMPRESSIONS', 'REACH'],
        events: [],
    },
    OUTCOME_ENGAGEMENT: {
        label: 'Engagement',
        goals: ['POST_ENGAGEMENT', 'THRUPLAY'],
        events: [],
    },
    OUTCOME_AWARENESS: {
        label: 'Awareness',
        goals: ['REACH', 'IMPRESSIONS', 'THRUPLAY'],
        events: [],
    },
};

export const SPECIAL_CATEGORIES = [
    'HOUSING',
    'EMPLOYMENT',
    'FINANCIAL_PRODUCTS_SERVICES',
    'ISSUES_ELECTIONS_POLITICS',
];
export const PLACEMENTS = {
    facebook: {
        label: 'Facebook',
        positions: {
            feed: 'Feed',
            story: 'Stories',
            facebook_reels: 'Reels',
            marketplace: 'Marketplace',
            video_feeds: 'Video feeds',
            right_hand_column: 'Right column',
            search: 'Search results',
            instream_video: 'In-stream video',
        },
    },
    instagram: {
        label: 'Instagram',
        positions: {
            stream: 'Feed',
            story: 'Stories',
            reels: 'Reels',
            explore: 'Explore',
            explore_home: 'Explore home',
            profile_feed: 'Profile feed',
            ig_search: 'Search results',
        },
    },
    audience_network: {
        label: 'Audience Network',
        positions: { classic: 'Native, banner and interstitial', rewarded_video: 'Rewarded video' },
    },
    messenger: { label: 'Messenger', positions: { messenger_home: 'Inbox', story: 'Stories' } },
};
export const TRACKING_MACROS = {
    ad_id: '{{ad.id}}',
    adset_id: '{{adset.id}}',
    campaign_id: '{{campaign.id}}',
    ad_name: '{{ad.name}}',
    adset_name: '{{adset.name}}',
    campaign_name: '{{campaign.name}}',
    source: '{{site_source_name}}',
    placement: '{{placement}}',
};
export const defaultTrackingParameters = Object.entries(TRACKING_MACROS)
    .map(([key, value]) => `${key}=${value}`)
    .join('&');

export const MEDIA_LIMITS = { image: 10 * 1024 * 1024, video: 500 * 1024 * 1024 };
export const MEDIA_EXTENSIONS = {
    'image/jpeg': 'jpg',
    'image/png': 'png',
    'image/gif': 'gif',
    'image/webp': 'webp',
    'video/mp4': 'mp4',
    'video/quicktime': 'mov',
    'video/x-msvideo': 'avi',
    'video/webm': 'webm',
};

export function defaultWizardState() {
    return {
        currentStep: 1,
        leadRouter: null,
        selectedAdAccount: null,
        campaignData: {
            id: null,
            name: '',
            objective: 'OUTCOME_SALES',
            budgetType: 'ABO',
            dailyBudget: '',
            bidStrategy: 'LOWEST_COST_WITHOUT_CAP',
            bidAmount: '',
            status: 'PAUSED',
            specialAdCategories: [],
            specialAdCategoryCountries: [],
            fbCampaignId: null,
            isExisting: false,
        },
        adsetData: {
            id: null,
            name: '',
            optimizationGoal: 'OFFSITE_CONVERSIONS',
            dailyBudget: '',
            bidStrategy: 'LOWEST_COST_WITHOUT_CAP',
            bidAmount: '',
            targeting: {
                genders: [],
                publisher_platforms: ['facebook', 'instagram'],
                geo_locations: { countries: ['US'] },
                ageMin: 18,
                ageMax: 65,
            },
            advantageAudience: 0,
            startTime: '',
            pixelId: '',
            conversionEvent: 'PURCHASE',
            attributionSetting: '7d_click',
            status: 'PAUSED',
            fbAdsetId: null,
            isExisting: false,
        },
        creativeData: {
            creativeName: '',
            creatives: [],
            bodies: [''],
            headlines: [''],
            description: '',
            cta: 'LEARN_MORE',
            websiteUrl: '',
            pageId: '',
            instagramId: null,
            urlParameters: defaultTrackingParameters,
            groupMode: 'single',
            splitBy: 'count',
            splitValue: 2,
            adGroups: [],
        },
        adsData: [],
        publishProgress: null,
    };
}

export function normalizeObjective(objective, adset) {
    const config = OBJECTIVES[objective];
    if (!config) return adset;
    const optimizationGoal = config.goals.includes(adset.optimizationGoal)
        ? adset.optimizationGoal
        : config.goals[0];
    const conversionEvent =
        optimizationGoal === 'OFFSITE_CONVERSIONS'
            ? config.events.includes(adset.conversionEvent)
                ? adset.conversionEvent
                : config.events[0]
            : '';
    return { ...adset, optimizationGoal, conversionEvent };
}

export const GROUP_MODES = ['single', 'split_even', 'split_smart', 'manual'];

export function isMultiGroupMode(creativeData, adsetData = null) {
    if (adsetData?.isExisting) return false;
    return ['split_even', 'split_smart', 'manual'].includes(creativeData?.groupMode);
}

export function formatDefaultGroupName(baseName, index) {
    const clean = String(baseName || '').trim();
    return clean ? `${clean} - Group ${index}` : `Ad Group ${index}`;
}

export function createAdGroup(overrides = {}) {
    return {
        id: crypto.randomUUID(),
        name: '',
        dailyBudget: '',
        rationale: '',
        creativeIds: [],
        creatives: [],
        bodies: [''],
        headlines: [''],
        description: '',
        ...overrides,
    };
}

export function nextClonedGroupName(sourceName, existingGroups = [], baseName = '') {
    const used = new Set(
        existingGroups.map((group) => String(group.name || '').trim().toLowerCase()),
    );
    const trimmed = String(sourceName || '').trim();
    const numbered = trimmed.match(/^(.*?)(\d+)$/);
    if (numbered) {
        const prefix = numbered[1];
        let num = parseInt(numbered[2], 10) + 1;
        while (used.has(`${prefix}${num}`.toLowerCase())) num += 1;
        return `${prefix}${num}`;
    }
    if (trimmed) {
        let num = 2;
        while (used.has(`${trimmed} ${num}`.toLowerCase())) num += 1;
        return `${trimmed} ${num}`;
    }
    let num = existingGroups.length + 1;
    while (used.has(formatDefaultGroupName(baseName, num).toLowerCase())) num += 1;
    return formatDefaultGroupName(baseName, num);
}

export function cloneAdGroupWithoutMedia(sourceGroup, existingGroups = [], baseName = '') {
    const copiedBodies =
        Array.isArray(sourceGroup.bodies) && sourceGroup.bodies.length
            ? [...sourceGroup.bodies]
            : [''];
    const copiedHeadlines =
        Array.isArray(sourceGroup.headlines) && sourceGroup.headlines.length
            ? [...sourceGroup.headlines]
            : [''];
    return createAdGroup({
        name: nextClonedGroupName(sourceGroup.name, existingGroups, baseName),
        dailyBudget: sourceGroup.dailyBudget || '',
        rationale: '',
        creativeIds: [],
        creatives: [],
        bodies: copiedBodies,
        headlines: copiedHeadlines,
        description: sourceGroup.description || '',
    });
}

export function splitCreativesEvenly(
    creatives,
    { splitBy = 'count', splitValue = 2, baseName = '', copyMultiplier = 1, previousGroups = [] } = {},
) {
    const list = creatives || [];
    if (!list.length) return [];
    const safeValue = Math.max(1, Math.floor(Number(splitValue) || 1));
    const chunks = [];
    if (splitBy === 'per_group') {
        const perGroup = Math.max(1, Math.floor(safeValue / Math.max(1, copyMultiplier)));
        for (let i = 0; i < list.length; i += perGroup) {
            chunks.push(list.slice(i, i + perGroup));
        }
    } else {
        const groupCount = Math.min(safeValue, list.length);
        const baseSize = Math.floor(list.length / groupCount);
        const remainder = list.length % groupCount;
        let offset = 0;
        for (let i = 0; i < groupCount; i += 1) {
            const size = baseSize + (i < remainder ? 1 : 0);
            chunks.push(list.slice(offset, offset + size));
            offset += size;
        }
    }
    return chunks.map((chunk, index) => {
        const previous = previousGroups[index];
        return createAdGroup({
            id: previous?.id || crypto.randomUUID(),
            name: previous?.name?.trim() ? previous.name : formatDefaultGroupName(baseName, index + 1),
            dailyBudget: previous?.dailyBudget || '',
            rationale: '',
            creativeIds: chunk.map((item) => item.id),
        });
    });
}

export function moveCreativeBetweenGroups(groups, creativeId, fromGroupId, toGroupId) {
    if (!creativeId || fromGroupId === toGroupId) return groups;
    return groups.map((group) => {
        if (group.id === fromGroupId) {
            return {
                ...group,
                creativeIds: (group.creativeIds || []).filter((id) => id !== creativeId),
            };
        }
        if (group.id === toGroupId) {
            const existing = group.creativeIds || [];
            return {
                ...group,
                creativeIds: existing.includes(creativeId) ? existing : [...existing, creativeId],
            };
        }
        return group;
    });
}

export function resolveAdGroups(state) {
    const creative = state?.creativeData || {};
    const adset = state?.adsetData || {};
    if (!isMultiGroupMode(creative, adset)) {
        return [
            {
                id: adset.id || 'default-adset',
                name: adset.name || '',
                dailyBudget: adset.dailyBudget || '',
                isExisting: !!adset.isExisting,
                fbAdsetId: adset.fbAdsetId || null,
                rationale: '',
                creatives: creative.creatives || [],
                bodies: creative.bodies || [''],
                headlines: creative.headlines || [''],
                description: creative.description || '',
            },
        ];
    }
    if (creative.groupMode === 'manual') {
        return (creative.adGroups || []).map((group) => ({
            id: group.id,
            name: group.name || '',
            dailyBudget: group.dailyBudget?.trim() || adset.dailyBudget || '',
            dailyBudgetOverride: group.dailyBudget?.trim() || '',
            isExisting: false,
            fbAdsetId: null,
            rationale: group.rationale || '',
            creatives: group.creatives || [],
            bodies: group.bodies || [''],
            headlines: group.headlines || [''],
            description: group.description || '',
        }));
    }
    const creativeById = new Map((creative.creatives || []).map((item) => [item.id, item]));
    return (creative.adGroups || []).map((group) => ({
        id: group.id,
        name: group.name || '',
        dailyBudget: group.dailyBudget?.trim() || adset.dailyBudget || '',
        dailyBudgetOverride: group.dailyBudget?.trim() || '',
        isExisting: false,
        fbAdsetId: null,
        rationale: group.rationale || '',
        creatives: (group.creativeIds || []).map((id) => creativeById.get(id)).filter(Boolean),
        bodies: creative.bodies || [''],
        headlines: creative.headlines || [''],
        description: creative.description || '',
    }));
}

export function buildAdSetsPayload(state) {
    if (!isMultiGroupMode(state?.creativeData, state?.adsetData)) return null;
    const activeGroupIds = new Set((state.adsData || []).map((ad) => ad.adGroupId).filter(Boolean));
    const resolved = resolveAdGroups(state);
    const groups = activeGroupIds.size
        ? resolved.filter((group) => activeGroupIds.has(group.id))
        : resolved;
    return groups.map((group) => ({
        ...state.adsetData,
        id: group.id,
        name: group.name,
        dailyBudget: group.dailyBudget?.trim() || state.adsetData.dailyBudget,
        isExisting: false,
        fbAdsetId: null,
        status: 'PAUSED',
    }));
}

export const stripFileExtension = (name) => String(name || '').replace(/\.[^.]+$/, '');
export function buildAdVariants(creativeData, previous = [], adsetData = null) {
    const ads = [];
    if (isMultiGroupMode(creativeData, adsetData)) {
        const groups = resolveAdGroups({ creativeData, adsetData });
        for (const group of groups) {
            const headlines = (group.headlines || [])
                .map((text, index) => ({ text, index }))
                .filter((v) => v.text.trim());
            const bodies = (group.bodies || [])
                .map((text, index) => ({ text, index }))
                .filter((v) => v.text.trim());
            for (const creative of group.creatives || [])
                for (const headline of headlines)
                    for (const body of bodies) {
                        const key = `${group.id}:${creative.id}:${headline.index}:${body.index}`;
                        const existing = previous.find((ad) => ad.variantKey === key);
                        const baseName =
                            stripFileExtension(creative.name).trim().replace(/\s+/g, '_') || 'creative';
                        ads.push({
                            id: existing?.id || crypto.randomUUID(),
                            variantKey: key,
                            name:
                                existing?.name ??
                                `${baseName}${headlines.length * bodies.length > 1 ? `_H${headline.index + 1}B${body.index + 1}` : ''}`,
                            creativeId: creative.id,
                            headlineIndex: headline.index,
                            bodyIndex: body.index,
                            mediaType: creative.mediaType || 'image',
                            status: 'PAUSED',
                            ...(existing || {}),
                            adGroupId: group.id,
                            adGroupName: group.name,
                        });
                    }
        }
        return ads;
    }
    const headlines = (creativeData.headlines || [])
        .map((text, index) => ({ text, index }))
        .filter((v) => v.text.trim());
    const bodies = (creativeData.bodies || [])
        .map((text, index) => ({ text, index }))
        .filter((v) => v.text.trim());
    for (const creative of creativeData.creatives || [])
        for (const headline of headlines)
            for (const body of bodies) {
                const key = `${creative.id}:${headline.index}:${body.index}`;
                const existing = previous.find((ad) => ad.variantKey === key);
                const baseName =
                    stripFileExtension(creative.name).trim().replace(/\s+/g, '_') || 'creative';
                ads.push({
                    id: existing?.id || crypto.randomUUID(),
                    variantKey: key,
                    name:
                        existing?.name ??
                        `${baseName}${headlines.length * bodies.length > 1 ? `_H${headline.index + 1}B${body.index + 1}` : ''}`,
                    creativeId: creative.id,
                    headlineIndex: headline.index,
                    bodyIndex: body.index,
                    mediaType: creative.mediaType || 'image',
                    status: 'PAUSED',
                    ...(existing || {}),
                });
            }
    return ads;
}

export function validateWizard(state, step = null) {
    const {
        campaignData: campaign,
        adsetData: adset,
        creativeData: creative,
        selectedAdAccount: account,
    } = state;
    const errors = [];
    const add = (field, message) => errors.push({ field, message });
    const check = (n) => step === null || step === n;
    const budget = (data, prefix) => {
        const currency = account?.currency || 'USD';
        if (account && account.minDailyBudget == null)
            add(`${prefix}.dailyBudget`, 'Sync the ad account to load its minimum daily budget.');
        try {
            const minor = moneyToMinor(data.dailyBudget, currency);
            const min = Math.max(1, Number(account?.minDailyBudget || 1));
            if (minor < min)
                add(
                    `${prefix}.dailyBudget`,
                    `Daily budget must be at least ${minorToMoney(min, currency)} ${account?.currency || ''}.`,
                );
        } catch (error) {
            add(`${prefix}.dailyBudget`, error.message);
        }
        if (['COST_CAP', 'LOWEST_COST_WITH_BID_CAP'].includes(data.bidStrategy)) {
            try {
                if (moneyToMinor(data.bidAmount, currency) < 1) throw new Error();
            } catch {
                add(`${prefix}.bidAmount`, 'Enter a positive bid amount.');
            }
        }
    };
    if (check(1) && !account) add('selectedAdAccount', 'Select an ad account.');
    if (check(2)) {
        if (!campaign.name?.trim()) add('campaignData.name', 'Campaign Name is required.');
        if (!OBJECTIVES[campaign.objective])
            add('campaignData.objective', 'Select a supported website campaign objective.');
        if (!campaign.isExisting && campaign.budgetType === 'CBO') budget(campaign, 'campaignData');
        if (campaign.specialAdCategories?.length && !campaign.specialAdCategoryCountries?.length)
            add(
                'campaignData.specialAdCategoryCountries',
                'Select the countries for the special ad category.',
            );
    }
    if (check(3) && !adset.isExisting) {
        if (!adset.name?.trim()) add('adsetData.name', 'Ad Set Name is required.');
        const config = OBJECTIVES[campaign.objective];
        if (!config?.goals.includes(adset.optimizationGoal))
            add(
                'adsetData.optimizationGoal',
                'Optimization goal is incompatible with the campaign objective.',
            );
        if (adset.optimizationGoal === 'OFFSITE_CONVERSIONS') {
            if (!adset.pixelId) add('adsetData.pixelId', 'Select a Facebook Pixel.');
            if (!config?.events.includes(adset.conversionEvent))
                add(
                    'adsetData.conversionEvent',
                    'Conversion event is incompatible with the campaign objective.',
                );
        }
        if (campaign.budgetType === 'ABO') budget(adset, 'adsetData');
        if (
            !['countries', 'regions', 'cities', 'geo_markets'].some(
                (key) => adset.targeting.geo_locations?.[key]?.length,
            )
        )
            add('adsetData.targeting', 'Include at least one country, region, or city.');
        if (
            adset.targeting.ageMin < 18 ||
            adset.targeting.ageMax > 65 ||
            adset.targeting.ageMin > adset.targeting.ageMax
        )
            add(
                'adsetData.targeting',
                'Target ages must be between 18 and 65; minimum cannot exceed maximum.',
            );
        const platforms = adset.targeting.publisher_platforms;
        if (platforms && !platforms.length)
            add('adsetData.targeting', 'Select at least one placement.');
        for (const platform of platforms || [])
            if (adset.targeting[`${platform}_positions`]?.length === 0)
                add(
                    'adsetData.targeting',
                    `Select at least one ${PLACEMENTS[platform]?.label || platform} placement.`,
                );
        try {
            if (!adset.startTime) throw new Error('Start Date and Time is required.');
            const utc = accountTimeToUtc(adset.startTime, account?.timezone);
            if (Date.parse(utc) <= Date.now()) throw new Error('Start time must be in the future.');
        } catch (error) {
            add('adsetData.startTime', error.message);
        }
    }
    if (check(4)) {
        const validateMediaList = (mediaList, fieldName) => {
            for (const media of mediaList || []) {
                if (
                    media.needsUpload ||
                    (!media.file && !media.previewUrl && !media.imageUrl && !media.videoUrl)
                )
                    add(
                        fieldName,
                        `Re-upload ${media.name || 'missing media'} before continuing.`,
                    );
                if (
                    media.file &&
                    (!MEDIA_EXTENSIONS[media.file.type] ||
                        media.file.size > MEDIA_LIMITS[media.mediaType || 'image'])
                )
                    add(
                        fieldName,
                        `${media.name}: use a supported image up to 10 MB or video up to 500 MB.`,
                    );
            }
        };
        const multiGroup = isMultiGroupMode(creative, adset);
        if (!multiGroup) {
            validateMediaList(creative.creatives, 'creativeData.creatives');
            if (!creative.creativeName?.trim())
                add('creativeData.creativeName', 'Creative Name is required.');
            if (!creative.creatives?.length)
                add('creativeData.creatives', 'Upload at least one image or video.');
            if (!creative.bodies?.some((v) => v.trim()))
                add('creativeData.bodies', 'Primary text is required.');
            if (!creative.headlines?.some((v) => v.trim()))
                add('creativeData.headlines', 'A headline is required.');
        } else if (creative.groupMode === 'manual') {
            const groups = creative.adGroups || [];
            if (!groups.length) {
                add('creativeData.adGroups', 'Add at least one ad group.');
            }
            groups.forEach((group, index) => {
                const label = group.name?.trim() || `Ad Group ${index + 1}`;
                const fieldPrefix = `creativeData.adGroups.${group.id}`;
                if (!group.name?.trim())
                    add(`${fieldPrefix}.name`, `Ad Group ${index + 1}: name is required.`);
                if (!group.creatives?.length)
                    add(`${fieldPrefix}.creatives`, `${label}: upload or select at least one image or video.`);
                validateMediaList(group.creatives, `${fieldPrefix}.creatives`);
                if (!group.bodies?.some((v) => v.trim()))
                    add(`${fieldPrefix}.bodies`, `${label}: primary text is required.`);
                if (!group.headlines?.some((v) => v.trim()))
                    add(`${fieldPrefix}.headlines`, `${label}: a headline is required.`);
                if (campaign.budgetType === 'ABO' && group.dailyBudget?.trim()) {
                    budget({ dailyBudget: group.dailyBudget, bidStrategy: adset.bidStrategy, bidAmount: adset.bidAmount }, fieldPrefix);
                }
            });
        } else {
            validateMediaList(creative.creatives, 'creativeData.creatives');
            if (!creative.creatives?.length)
                add('creativeData.creatives', 'Upload at least one image or video.');
            if (!creative.bodies?.some((v) => v.trim()))
                add('creativeData.bodies', 'Primary text is required.');
            if (!creative.headlines?.some((v) => v.trim()))
                add('creativeData.headlines', 'A headline is required.');
            const groups = creative.adGroups || [];
            if (!groups.length) {
                add(
                    'creativeData.adGroups',
                    creative.groupMode === 'split_smart'
                        ? 'Run Smart AI Split to create ad groups from your creatives.'
                        : 'Configure your split settings to create ad groups.',
                );
            } else {
                const assignedIds = new Set();
                const validIds = new Set((creative.creatives || []).map((item) => item.id));
                groups.forEach((group, index) => {
                    const label = group.name?.trim() || `Ad Group ${index + 1}`;
                    const fieldPrefix = `creativeData.adGroups.${group.id}`;
                    if (!group.name?.trim())
                        add(`${fieldPrefix}.name`, `Ad Group ${index + 1}: name is required.`);
                    const groupIds = (group.creativeIds || []).filter((id) => validIds.has(id));
                    if (!groupIds.length)
                        add(`${fieldPrefix}.creatives`, `${label}: assign at least one creative or remove this empty group.`);
                    groupIds.forEach((id) => assignedIds.add(id));
                    if (campaign.budgetType === 'ABO' && group.dailyBudget?.trim()) {
                        budget({ dailyBudget: group.dailyBudget, bidStrategy: adset.bidStrategy, bidAmount: adset.bidAmount }, fieldPrefix);
                    }
                });
                if (creative.creatives?.some((item) => !assignedIds.has(item.id))) {
                    add(
                        'creativeData.adGroups',
                        creative.groupMode === 'split_smart'
                            ? 'Some selected creatives are not assigned to a group. Re-run Smart AI Split.'
                            : 'Some selected creatives are not assigned to an ad group.',
                    );
                }
            }
        }
        if (!creative.pageId) add('creativeData.pageId', 'Select a Facebook Page.');
        try {
            if (!['http:', 'https:'].includes(new URL(creative.websiteUrl).protocol))
                throw new Error();
        } catch {
            add(
                'creativeData.websiteUrl',
                'Website URL is required and must start with https:// or http://.',
            );
        }
        if (creative.urlParameters?.startsWith('?') || /[\s#]/.test(creative.urlParameters || ''))
            add(
                'creativeData.urlParameters',
                'Enter URL parameters without a leading ?, spaces, or #.',
            );
    }
    if (check(5)) {
        if (state.adsData.length === 0 || state.adsData.some((ad) => !ad.name?.trim()))
            add('adsData', 'Add at least one ad and name every ad.');
        if (isMultiGroupMode(creative, adset)) {
            const validGroupIds = new Set(resolveAdGroups(state).map((group) => group.id));
            if (state.adsData.some((ad) => !validGroupIds.has(ad.adGroupId)))
                add('adsData', 'Each ad must belong to a valid ad group.');
        }
    }
    return errors;
}

export function presetFromState(state) {
    const {
        id: _campaignId,
        fbCampaignId: _fbCampaignId,
        isExisting: _existingCampaign,
        name: _campaignName,
        ...campaignData
    } = state.campaignData;
    const {
        id: _adsetId,
        fbAdsetId: _fbAdsetId,
        isExisting: _existingAdset,
        name: _adsetName,
        startTime: _startTime,
        ...adsetData
    } = state.adsetData;
    const {
        creatives: _media,
        creativeName: _creativeName,
        adGroups: _adGroups,
        groupMode: _groupMode,
        splitBy: _splitBy,
        splitValue: _splitValue,
        ...creativeData
    } = state.creativeData;
    return { campaignData, adsetData, creativeData };
}

export function applyPreset(state, preset) {
    if (preset.ad_account_id !== state.selectedAdAccount?.id)
        throw new Error('Choose a preset saved for this ad account.');
    return {
        ...state,
        campaignData: {
            ...state.campaignData,
            ...preset.settings.campaignData,
            id: null,
            fbCampaignId: null,
            isExisting: false,
            status: 'PAUSED',
        },
        adsetData: {
            ...state.adsetData,
            ...preset.settings.adsetData,
            id: null,
            fbAdsetId: null,
            isExisting: false,
            status: 'PAUSED',
        },
        creativeData: { ...state.creativeData, ...preset.settings.creativeData },
        adsData: [],
        publishProgress: null,
    };
}

export const CTA_OPTIONS = [
    'LEARN_MORE',
    'SHOP_NOW',
    'SIGN_UP',
    'CONTACT_US',
    'DOWNLOAD',
    'BOOK_NOW',
    'BUY_TICKETS',
    'GET_QUOTE',
    'DONATE_NOW',
];

export function formatInstagramAccountOption(account) {
    const handle = account.username
        ? account.username.startsWith('@')
            ? account.username
            : `@${account.username}`
        : account.name || account.id;
    const suffix = account.is_page_backed
        ? 'Use Facebook Page'
        : account.is_page_account
          ? 'Page Instagram'
          : '';
    return {
        id: account.id,
        name: suffix ? `${handle} (${suffix})` : handle,
    };
}
