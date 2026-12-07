import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  ApiRequestError,
  ConfirmationModal,
  FieldHelp,
  SearchableSelect,
  StatusBadge,
  apiFetch,
} from '@adstudio/ui';

describe('@adstudio/ui', () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    fetchMock.mockReset();
    vi.stubGlobal('fetch', fetchMock);
  });

  afterEach(() => {
    cleanup();
    vi.unstubAllGlobals();
  });

  describe('apiFetch', () => {
    it('returns typed JSON payload when response.ok is true', async () => {
      fetchMock.mockResolvedValueOnce(
        new Response(JSON.stringify({ id: 'test-brand-1', name: 'Acme' }), {
          status: 200,
          headers: { 'content-type': 'application/json' },
        }),
      );

      const result = await apiFetch<{ id: string; name: string }>('/api/v1/brands/test-brand-1');
      expect(result).toEqual({ id: 'test-brand-1', name: 'Acme' });
    });

    it('checks response.ok before .json() and rejects HTML 401 and 502 responses cleanly', async () => {
      const jsonSpy = vi.fn(async () => {
        throw new SyntaxError('Unexpected token < in JSON');
      });
      fetchMock.mockResolvedValueOnce({
        ok: false,
        status: 502,
        headers: new Headers({ 'content-type': 'text/html' }),
        text: async () => '<html><body>502 Bad Gateway</body></html>',
        json: jsonSpy,
      });

      await expect(apiFetch('/api/v1/campaigns')).rejects.toMatchObject({
        name: 'ApiRequestError',
        message: 'Request failed (502)',
        status: 502,
        code: 'HTTP_502',
        details: null,
      });
      expect(jsonSpy).not.toHaveBeenCalled();

      fetchMock.mockResolvedValueOnce(
        new Response('<!DOCTYPE html><title>401 Unauthorized</title>', {
          status: 401,
          headers: { 'content-type': 'text/html' },
        }),
      );
      await expect(apiFetch('/api/v1/auth/me')).rejects.toBeInstanceOf(ApiRequestError);
    });

    it('extracts canonical error envelope fields and legacy detail strings', async () => {
      fetchMock.mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            error: {
              code: 'BUDGET_TOO_LOW',
              message: 'Daily budget is below account minimum',
              details: { minimumMinor: 500 },
            },
          }),
          { status: 422, headers: { 'content-type': 'application/json' } },
        ),
      );

      await expect(apiFetch('/api/v1/delivery/jobs')).rejects.toMatchObject({
        name: 'ApiRequestError',
        message: 'Daily budget is below account minimum',
        status: 422,
        code: 'BUDGET_TOO_LOW',
        details: { minimumMinor: 500 },
      });

      fetchMock.mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: 'Invalid credentials' }), {
          status: 401,
          headers: { 'content-type': 'application/json' },
        }),
      );

      await expect(apiFetch('/api/v1/auth/login')).rejects.toMatchObject({
        name: 'ApiRequestError',
        message: 'Invalid credentials',
        status: 401,
      });
    });
  });

  describe('StatusBadge', () => {
    it('maps semantic statuses to consistent tones and accessible labels', () => {
      const { rerender } = render(<StatusBadge status="active" />);
      expect(screen.getByText('Active').closest('[data-tone]')).toHaveAttribute(
        'data-tone',
        'success',
      );

      for (const green of ['connected', 'succeeded']) {
        rerender(<StatusBadge status={green} />);
        expect(screen.getByText(new RegExp(green, 'i')).closest('[data-tone]')).toHaveAttribute(
          'data-tone',
          'success',
        );
      }

      for (const amber of ['queued', 'pending']) {
        rerender(<StatusBadge status={amber} />);
        expect(screen.getByText(new RegExp(amber, 'i')).closest('[data-tone]')).toHaveAttribute(
          'data-tone',
          'warning',
        );
      }

      for (const blue of ['working', 'running']) {
        rerender(<StatusBadge status={blue} />);
        expect(screen.getByText(new RegExp(blue, 'i')).closest('[data-tone]')).toHaveAttribute(
          'data-tone',
          'info',
        );
      }

      for (const red of ['failed', 'invalid', 'revoked']) {
        rerender(<StatusBadge status={red} />);
        expect(screen.getByText(new RegExp(red, 'i')).closest('[data-tone]')).toHaveAttribute(
          'data-tone',
          'danger',
        );
      }

      for (const neutral of ['paused', 'idle', 'archived']) {
        rerender(<StatusBadge status={neutral} />);
        expect(screen.getByText(new RegExp(neutral, 'i')).closest('[data-tone]')).toHaveAttribute(
          'data-tone',
          'neutral',
        );
      }

      rerender(<StatusBadge status="needs_reconciliation" label="Reconcile Meta Ad" />);
      expect(screen.getByText('Reconcile Meta Ad')).toBeInTheDocument();
    });
  });

  describe('ConfirmationModal', () => {
    it('renders accessible dialog variants, closes on Escape, and respects loading state', async () => {
      const onClose = vi.fn();
      const onConfirm = vi.fn();

      const { rerender } = render(
        <ConfirmationModal
          open={false}
          title="Delete campaign"
          description="This permanently removes the draft."
          variant="danger"
          onConfirm={onConfirm}
          onClose={onClose}
        />,
      );
      expect(screen.queryByRole('dialog')).not.toBeInTheDocument();

      rerender(
        <ConfirmationModal
          open={true}
          title="Delete campaign"
          description="This permanently removes the draft."
          confirmLabel="Delete draft"
          variant="danger"
          onConfirm={onConfirm}
          onClose={onClose}
        />,
      );

      const dialog = screen.getByRole('dialog', { name: 'Delete campaign' });
      expect(dialog).toHaveAttribute('aria-modal', 'true');
      expect(dialog).toHaveAttribute('data-variant', 'danger');
      expect(screen.getByText('This permanently removes the draft.')).toBeInTheDocument();

      fireEvent.keyDown(document, { key: 'Escape' });
      expect(onClose).toHaveBeenCalledTimes(1);

      fireEvent.click(screen.getByRole('button', { name: 'Delete draft' }));
      await waitFor(() => expect(onConfirm).toHaveBeenCalledTimes(1));

      onClose.mockClear();
      rerender(
        <ConfirmationModal
          open={true}
          title="Archive preset"
          description="Preset stays in history."
          variant="neutral"
          loading={true}
          onConfirm={onConfirm}
          onClose={onClose}
        />,
      );

      expect(screen.getByRole('dialog', { name: 'Archive preset' })).toHaveAttribute(
        'data-variant',
        'neutral',
      );
      fireEvent.keyDown(document, { key: 'Escape' });
      expect(onClose).not.toHaveBeenCalled();
    });
  });

  describe('SearchableSelect', () => {
    const options = [
      { id: 'test-brand-1', label: 'Alpha Skin Care', subtitle: 'Beauty' },
      { id: 'test-brand-2', label: 'Beta Solar', subtitle: 'Home Services' },
      { id: 'test-brand-3', label: 'Gamma Legal', subtitle: 'Legal' },
    ] as const;

    it('filters options, supports keyboard selection and clearing, and never emits raw IDs', () => {
      const onChange = vi.fn();
      const { rerender } = render(
        <SearchableSelect
          label="Brand"
          options={options}
          value={null}
          onChange={onChange}
        />,
      );

      const combobox = screen.getByRole('combobox', { name: 'Brand' });
      fireEvent.focus(combobox);
      fireEvent.change(combobox, { target: { value: 'Home' } });

      expect(screen.getByRole('option', { name: /Beta Solar/i })).toBeInTheDocument();
      expect(screen.queryByRole('option', { name: /Alpha Skin Care/i })).not.toBeInTheDocument();

      fireEvent.keyDown(combobox, { key: 'Enter' });
      expect(onChange).toHaveBeenCalledWith('test-brand-2');

      onChange.mockClear();
      rerender(
        <SearchableSelect
          label="Brand"
          options={options}
          value="test-brand-2"
          onChange={onChange}
        />,
      );
      expect(screen.getByRole('combobox', { name: 'Brand' })).toHaveValue('Beta Solar');

      fireEvent.focus(combobox);
      fireEvent.change(combobox, { target: { value: 'raw-unmatched-id' } });
      fireEvent.keyDown(combobox, { key: 'Escape' });
      expect(onChange).not.toHaveBeenCalled();
      expect(screen.getByRole('combobox', { name: 'Brand' })).toHaveValue('Beta Solar');

      fireEvent.click(screen.getByRole('button', { name: 'Clear Brand' }));
      expect(onChange).toHaveBeenCalledWith(null);
    });
  });

  describe('FieldHelp', () => {
    it('toggles accessible tooltip without submitting parent forms and closes on Escape', () => {
      const onSubmit = vi.fn((event: React.FormEvent) => event.preventDefault());
      render(
        <form onSubmit={onSubmit}>
          <FieldHelp
            label="Daily Budget"
            content="Entered in workspace currency and stored in integer minor units."
          />
        </form>,
      );

      const trigger = screen.getByRole('button', { name: 'Help for Daily Budget' });
      expect(trigger).toHaveAttribute('aria-expanded', 'false');
      expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();

      fireEvent.click(trigger);
      expect(onSubmit).not.toHaveBeenCalled();
      expect(trigger).toHaveAttribute('aria-expanded', 'true');
      expect(screen.getByRole('tooltip')).toHaveTextContent(
        'Entered in workspace currency and stored in integer minor units.',
      );

      fireEvent.keyDown(document, { key: 'Escape' });
      expect(trigger).toHaveAttribute('aria-expanded', 'false');
      expect(screen.queryByRole('tooltip')).not.toBeInTheDocument();
    });
  });
});
