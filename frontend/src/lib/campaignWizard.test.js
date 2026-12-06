import { describe, expect, it } from 'vitest';
import {
    buildAdSetsPayload,
    buildAdVariants,
    cloneAdGroupWithoutMedia,
    createAdGroup,
    defaultWizardState,
    moveCreativeBetweenGroups,
    presetFromState,
    resolveAdGroups,
    splitCreativesEvenly,
    validateWizard,
} from './campaignWizard';

const makeCreatives = (count) =>
    Array.from({ length: count }, (_, i) => ({
        id: `creative-${i + 1}`,
        name: `ad-${i + 1}.png`,
        mediaType: 'image',
        previewUrl: `https://example.com/ad-${i + 1}.png`,
        asset: { id: `creative-${i + 1}`, analysis_status: 'ready' },
    }));

const validBaseState = () => {
    const state = defaultWizardState();
    state.selectedAdAccount = { id: 'act_123', currency: 'USD', minDailyBudget: 100, timezone: 'UTC' };
    state.campaignData.name = 'Test Campaign';
    state.adsetData.id = 'base-adset';
    state.adsetData.name = 'Prospecting';
    state.adsetData.dailyBudget = '50';
    state.adsetData.pixelId = 'px_1';
    state.adsetData.startTime = '2099-01-01T12:00';
    state.creativeData.creativeName = 'Prospecting';
    state.creativeData.pageId = 'page_1';
    state.creativeData.websiteUrl = 'https://example.com/offer';
    state.creativeData.bodies = ['Primary body'];
    state.creativeData.headlines = ['Primary headline'];
    state.creativeData.description = 'Short desc';
    return state;
};

describe('splitCreativesEvenly', () => {
    it('splits 50 creatives into 5 ad groups of 10 by group count', () => {
        const groups = splitCreativesEvenly(makeCreatives(50), {
            splitBy: 'count',
            splitValue: 5,
            baseName: 'Launch',
        });
        expect(groups).toHaveLength(5);
        expect(groups.map((g) => g.creativeIds.length)).toEqual([10, 10, 10, 10, 10]);
        expect(groups[0].name).toBe('Launch - Group 1');
        expect(groups[4].name).toBe('Launch - Group 5');
    });

    it('distributes remainder evenly when splitting by group count', () => {
        const groups = splitCreativesEvenly(makeCreatives(11), {
            splitBy: 'count',
            splitValue: 3,
            baseName: 'Launch',
        });
        expect(groups.map((g) => g.creativeIds.length)).toEqual([4, 4, 3]);
    });

    it('splits 50 creatives by max ads per ad group', () => {
        const groups = splitCreativesEvenly(makeCreatives(50), {
            splitBy: 'per_group',
            splitValue: 10,
            baseName: 'Scale',
        });
        expect(groups).toHaveLength(5);
        expect(groups.map((g) => g.creativeIds.length)).toEqual([10, 10, 10, 10, 10]);
    });

    it('accounts for copy multiplier when splitting by max ads per group', () => {
        const groups = splitCreativesEvenly(makeCreatives(10), {
            splitBy: 'per_group',
            splitValue: 5,
            copyMultiplier: 2,
            baseName: 'Scale',
        });
        // floor(5 / 2) = 2 creatives per group -> 5 groups of 2 creatives (4 ads each)
        expect(groups.map((g) => g.creativeIds.length)).toEqual([2, 2, 2, 2, 2]);
    });

    it('preserves edited group IDs, names, and budget overrides when re-splitting', () => {
        const prev = [
            createAdGroup({ id: 'keep-1', name: 'Custom Name', dailyBudget: '75' }),
        ];
        const groups = splitCreativesEvenly(makeCreatives(4), {
            splitBy: 'count',
            splitValue: 2,
            baseName: 'Launch',
            previousGroups: prev,
        });
        expect(groups[0].id).toBe('keep-1');
        expect(groups[0].name).toBe('Custom Name');
        expect(groups[0].dailyBudget).toBe('75');
        expect(groups[1].name).toBe('Launch - Group 2');
    });
});

describe('cloneAdGroupWithoutMedia', () => {
    it('copies headlines, primary texts, description, and budget while clearing media', () => {
        const source = createAdGroup({
            name: 'Prospecting - Group 1',
            dailyBudget: '100',
            creatives: makeCreatives(3),
            creativeIds: ['creative-1', 'creative-2', 'creative-3'],
            headlines: ['Headline A', 'Headline B'],
            bodies: ['Body A'],
            description: 'Special offer',
        });
        const cloned = cloneAdGroupWithoutMedia(source, [source], 'Prospecting');
        expect(cloned.id).not.toBe(source.id);
        expect(cloned.name).toBe('Prospecting - Group 2');
        expect(cloned.dailyBudget).toBe('100');
        expect(cloned.headlines).toEqual(['Headline A', 'Headline B']);
        expect(cloned.bodies).toEqual(['Body A']);
        expect(cloned.description).toBe('Special offer');
        expect(cloned.creatives).toEqual([]);
        expect(cloned.creativeIds).toEqual([]);
        // Mutating cloned copy does not mutate source
        cloned.headlines[0] = 'Edited';
        expect(source.headlines[0]).toBe('Headline A');
    });

    it('avoids duplicate group names when cloning repeatedly', () => {
        const g1 = createAdGroup({ name: 'Offer - Group 1' });
        const g2 = createAdGroup({ name: 'Offer - Group 2' });
        const g3 = cloneAdGroupWithoutMedia(g1, [g1, g2], 'Offer');
        expect(g3.name).toBe('Offer - Group 3');
    });
});

describe('moveCreativeBetweenGroups', () => {
    it('moves a creative ID cleanly from one group to another', () => {
        const g1 = createAdGroup({ id: 'g1', creativeIds: ['c1', 'c2'] });
        const g2 = createAdGroup({ id: 'g2', creativeIds: ['c3'] });
        const updated = moveCreativeBetweenGroups([g1, g2], 'c2', 'g1', 'g2');
        expect(updated[0].creativeIds).toEqual(['c1']);
        expect(updated[1].creativeIds).toEqual(['c3', 'c2']);
    });
});

describe('multi-group variants, validation, presets, and adsets payload', () => {
    it('builds ad variants scoped to each manual group with distinct copy', () => {
        const state = validBaseState();
        const g1 = createAdGroup({
            id: 'g1',
            name: 'UGC Angles',
            creatives: makeCreatives(2),
            headlines: ['UGC Headline'],
            bodies: ['UGC Body'],
            description: 'UGC Desc',
        });
        const g2 = createAdGroup({
            id: 'g2',
            name: 'Studio Angles',
            creatives: [makeCreatives(3)[2]],
            headlines: ['Studio H1', 'Studio H2'],
            bodies: ['Studio Body'],
            description: 'Studio Desc',
            dailyBudget: '80',
        });
        state.creativeData.groupMode = 'manual';
        state.creativeData.adGroups = [g1, g2];

        const ads = buildAdVariants(state.creativeData, [], state.adsetData);
        expect(ads).toHaveLength(4);
        expect(ads.filter((ad) => ad.adGroupId === 'g1')).toHaveLength(2);
        expect(ads.filter((ad) => ad.adGroupId === 'g2')).toHaveLength(2);

        state.adsData = ads;
        expect(validateWizard(state, 4)).toEqual([]);
        expect(validateWizard(state, 5)).toEqual([]);

        const adsetsPayload = buildAdSetsPayload(state);
        expect(adsetsPayload).toHaveLength(2);
        expect(adsetsPayload[0]).toMatchObject({ id: 'g1', name: 'UGC Angles', dailyBudget: '50' });
        expect(adsetsPayload[1]).toMatchObject({ id: 'g2', name: 'Studio Angles', dailyBudget: '80' });
    });

    it('validates ABO per-group budget override and missing manual media', () => {
        const state = validBaseState();
        state.creativeData.groupMode = 'manual';
        state.creativeData.adGroups = [
            createAdGroup({
                id: 'g1',
                name: 'Empty Group',
                dailyBudget: '0.10',
                creatives: [],
                headlines: ['H'],
                bodies: ['B'],
            }),
        ];
        const errors = validateWizard(state, 4);
        expect(errors.some((e) => e.field === 'creativeData.adGroups.g1.creatives')).toBe(true);
        expect(errors.some((e) => e.field === 'creativeData.adGroups.g1.dailyBudget')).toBe(true);
    });

    it('strips ad group state from saved presets', () => {
        const state = validBaseState();
        state.creativeData.groupMode = 'split_even';
        state.creativeData.adGroups = [createAdGroup({ name: 'G1' })];
        const preset = presetFromState(state);
        expect(preset.creativeData.adGroups).toBeUndefined();
        expect(preset.creativeData.groupMode).toBeUndefined();
        expect(resolveAdGroups({ ...state, adsetData: { ...state.adsetData, isExisting: true } })).toHaveLength(1);
    });
});
