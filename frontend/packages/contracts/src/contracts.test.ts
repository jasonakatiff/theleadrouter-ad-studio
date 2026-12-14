import { describe, expect, it } from 'vitest';
import {
  DELIVERY_JOB_MACHINE,
  INSTALLATION_SETUP_MACHINE,
  InvalidStateTransitionError,
  PLUGIN_RUN_MACHINE,
  defineStateMachine,
  formatMinorUnits,
  parseMajorToMinor,
  type ApiErrorCode,
  type ApiErrorDetail,
  type ApiErrorEnvelope,
  type PaginatedResponse,
  type PaginationMeta,
} from '@adstudio/contracts';

describe('@adstudio/contracts', () => {
  it('exposes canonical error envelope and pagination contract shapes', () => {
    const code: ApiErrorCode = 'VALIDATION_ERROR';
    const detail: ApiErrorDetail = {
      code,
      message: 'Budget is below account minimum.',
      details: { minDailyBudgetMinor: 500 },
    };
    const envelope: ApiErrorEnvelope = { error: detail };
    const pagination: PaginationMeta = {
      total: 42,
      limit: 20,
      offset: 0,
      hasMore: true,
    };
    const page: PaginatedResponse<{ id: string }> = {
      data: [{ id: 'test-item-1' }],
      pagination,
    };

    expect(envelope.error.code).toBe('VALIDATION_ERROR');
    expect(envelope.error.details).toEqual({ minDailyBudgetMinor: 500 });
    expect(page.pagination.hasMore).toBe(true);
    expect(page.data).toHaveLength(1);
  });

  describe('defineStateMachine', () => {
    it('allows declared transitions and blocks undeclared or prototype-key transitions', () => {
      const machine = defineStateMachine('test_order', {
        draft: ['submitted', 'cancelled'],
        submitted: ['fulfilled', 'cancelled'],
        fulfilled: [],
        cancelled: [],
      } as const);

      expect(machine.canTransition('draft', 'submitted')).toBe(true);
      expect(machine.canTransition('submitted', 'fulfilled')).toBe(true);
      expect(machine.canTransition('fulfilled', 'draft')).toBe(false);
      expect(machine.canTransition('cancelled', 'submitted')).toBe(false);
      expect(
        machine.canTransition('toString' as 'draft', 'submitted'),
      ).toBe(false);
      expect(() => machine.assertTransition('draft', 'submitted')).not.toThrow();
      expect(() => machine.assertTransition('fulfilled', 'cancelled')).toThrow(
        InvalidStateTransitionError,
      );
      expect(() => machine.assertTransition('fulfilled', 'cancelled')).toThrow(
        /test_order.*fulfilled.*cancelled/i,
      );
    });
  });

  describe('backend DB CHECK state machines', () => {
    it('enforces delivery_jobs status transitions matching ck_delivery_job_status', () => {
      expect(DELIVERY_JOB_MACHINE.states).toEqual([
        'queued',
        'working',
        'succeeded',
        'failed',
        'needs_reconciliation',
        'cancelled',
      ]);

      expect(DELIVERY_JOB_MACHINE.canTransition('queued', 'working')).toBe(true);
      expect(DELIVERY_JOB_MACHINE.canTransition('queued', 'cancelled')).toBe(true);
      expect(DELIVERY_JOB_MACHINE.canTransition('queued', 'failed')).toBe(true);
      expect(DELIVERY_JOB_MACHINE.canTransition('working', 'queued')).toBe(true);
      expect(DELIVERY_JOB_MACHINE.canTransition('working', 'succeeded')).toBe(true);
      expect(DELIVERY_JOB_MACHINE.canTransition('working', 'failed')).toBe(true);
      expect(
        DELIVERY_JOB_MACHINE.canTransition('working', 'needs_reconciliation'),
      ).toBe(true);
      expect(DELIVERY_JOB_MACHINE.canTransition('failed', 'queued')).toBe(true);
      expect(
        DELIVERY_JOB_MACHINE.canTransition('needs_reconciliation', 'succeeded'),
      ).toBe(true);

      expect(
        DELIVERY_JOB_MACHINE.canTransition('needs_reconciliation', 'queued'),
      ).toBe(false);
      expect(DELIVERY_JOB_MACHINE.canTransition('succeeded', 'queued')).toBe(false);
      expect(DELIVERY_JOB_MACHINE.canTransition('cancelled', 'working')).toBe(false);
    });

    it('enforces plugin_runs status transitions matching ck_plugin_run_status', () => {
      expect(PLUGIN_RUN_MACHINE.states).toEqual([
        'queued',
        'running',
        'succeeded',
        'failed',
        'cancelled',
        'expired',
      ]);

      expect(PLUGIN_RUN_MACHINE.canTransition('queued', 'running')).toBe(true);
      expect(PLUGIN_RUN_MACHINE.canTransition('queued', 'cancelled')).toBe(true);
      expect(PLUGIN_RUN_MACHINE.canTransition('queued', 'expired')).toBe(true);
      expect(PLUGIN_RUN_MACHINE.canTransition('running', 'succeeded')).toBe(true);
      expect(PLUGIN_RUN_MACHINE.canTransition('running', 'failed')).toBe(true);
      expect(PLUGIN_RUN_MACHINE.canTransition('running', 'cancelled')).toBe(true);
      expect(PLUGIN_RUN_MACHINE.canTransition('running', 'expired')).toBe(true);

      expect(PLUGIN_RUN_MACHINE.canTransition('succeeded', 'running')).toBe(false);
      expect(PLUGIN_RUN_MACHINE.canTransition('failed', 'queued')).toBe(false);
      expect(PLUGIN_RUN_MACHINE.canTransition('expired', 'running')).toBe(false);
    });

    it('enforces installation_state setup_status transitions matching ck_installation_status', () => {
      expect(INSTALLATION_SETUP_MACHINE.states).toEqual([
        'pending',
        'in_progress',
        'deferred',
        'complete',
      ]);

      expect(
        INSTALLATION_SETUP_MACHINE.canTransition('pending', 'in_progress'),
      ).toBe(true);
      expect(
        INSTALLATION_SETUP_MACHINE.canTransition('pending', 'deferred'),
      ).toBe(true);
      expect(
        INSTALLATION_SETUP_MACHINE.canTransition('pending', 'complete'),
      ).toBe(true);
      expect(
        INSTALLATION_SETUP_MACHINE.canTransition('in_progress', 'deferred'),
      ).toBe(true);
      expect(
        INSTALLATION_SETUP_MACHINE.canTransition('in_progress', 'complete'),
      ).toBe(true);
      expect(
        INSTALLATION_SETUP_MACHINE.canTransition('deferred', 'in_progress'),
      ).toBe(true);
      expect(
        INSTALLATION_SETUP_MACHINE.canTransition('deferred', 'complete'),
      ).toBe(true);

      expect(
        INSTALLATION_SETUP_MACHINE.canTransition('complete', 'pending'),
      ).toBe(false);
      expect(
        INSTALLATION_SETUP_MACHINE.canTransition('complete', 'in_progress'),
      ).toBe(false);
    });
  });

  describe('minor-unit money helpers', () => {
    it('formats integer minor units without binary float drift', () => {
      expect(formatMinorUnits(1999)).toBe('19.99');
      expect(formatMinorUnits(29)).toBe('0.29');
      expect(formatMinorUnits(5)).toBe('0.05');
      expect(formatMinorUnits(0)).toBe('0.00');
      expect(formatMinorUnits(-0)).toBe('0.00');
      expect(formatMinorUnits(-1999)).toBe('-19.99');
      expect(formatMinorUnits(-5)).toBe('-0.05');
      expect(formatMinorUnits(1500, 0)).toBe('1500');
      expect(formatMinorUnits(12345, 3)).toBe('12.345');
    });

    it('rejects floats, NaN, infinities, and unsafe integers in formatMinorUnits', () => {
      for (const badMinor of [
        19.99,
        0.1,
        Number.NaN,
        Number.POSITIVE_INFINITY,
        Number.NEGATIVE_INFINITY,
        Number.MAX_SAFE_INTEGER + 1,
      ]) {
        expect(() => formatMinorUnits(badMinor)).toThrow();
      }
      expect(() => formatMinorUnits(100, -1)).toThrow();
      expect(() => formatMinorUnits(100, 2.5)).toThrow();
    });

    it('parses major-unit strings to exact safe integer minor units', () => {
      expect(parseMajorToMinor('19.99')).toBe(1999);
      expect(parseMajorToMinor('0.29')).toBe(29);
      expect(parseMajorToMinor('100')).toBe(10000);
      expect(parseMajorToMinor('12.5')).toBe(1250);
      expect(parseMajorToMinor('  42.05  ')).toBe(4205);
      expect(parseMajorToMinor('0')).toBe(0);
      expect(Object.is(parseMajorToMinor('-0.00'), 0)).toBe(true);
      expect(parseMajorToMinor('-19.99')).toBe(-1999);
      expect(parseMajorToMinor('1500', 0)).toBe(1500);
      expect(parseMajorToMinor('12.345', 3)).toBe(12345);
    });

    it('rejects floats, NaN, scientific notation, extra decimals, and overflow in parseMajorToMinor', () => {
      for (const badInput of [
        '',
        '   ',
        'NaN',
        'Infinity',
        '19.999',
        '1e2',
        '1.5e2',
        '.99',
        '19.',
        '19.9.9',
        '$19.99',
        '--5',
        '99999999999999999.99',
      ]) {
        expect(() => parseMajorToMinor(badInput)).toThrow();
      }
      expect(() => parseMajorToMinor('10.5', 0)).toThrow();
      expect(() => parseMajorToMinor(19.99 as unknown as string)).toThrow();
    });
  });
});
