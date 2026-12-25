import { useEffect, useId, useRef, useState } from 'react';
import { AlertTriangle, Info, Loader2, X } from 'lucide-react';

export type ConfirmationVariant = 'danger' | 'neutral';

export interface ConfirmationModalProps {
  open: boolean;
  title: string;
  description: string;
  confirmLabel?: string;
  cancelLabel?: string;
  variant?: ConfirmationVariant;
  loading?: boolean;
  onConfirm: () => void | Promise<void>;
  onClose: () => void;
}

export function ConfirmationModal({
  open,
  title,
  description,
  confirmLabel = 'Confirm',
  cancelLabel = 'Cancel',
  variant = 'neutral',
  loading = false,
  onConfirm,
  onClose,
}: ConfirmationModalProps) {
  const titleId = useId();
  const descriptionId = useId();
  const cancelRef = useRef<HTMLButtonElement | null>(null);
  const dialogRef = useRef<HTMLDivElement | null>(null);
  const [submitting, setSubmitting] = useState(false);

  const isBusy = loading || submitting;
  const isDanger = variant === 'danger';
  const Icon = isDanger ? AlertTriangle : Info;

  useEffect(() => {
    if (!open) {
      return;
    }

    const previousActive =
      document.activeElement instanceof HTMLElement ? document.activeElement : null;
    cancelRef.current?.focus();

    return () => {
      previousActive?.focus();
    };
  }, [open]);

  useEffect(() => {
    if (!open) {
      return;
    }

    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        if (!isBusy) {
          event.preventDefault();
          onClose();
        }
        return;
      }

      if (event.key === 'Tab' && dialogRef.current) {
        const focusable = Array.from(
          dialogRef.current.querySelectorAll<HTMLButtonElement>('button:not(:disabled)'),
        );
        if (focusable.length === 0) {
          return;
        }
        const first = focusable[0];
        const last = focusable[focusable.length - 1];
        if (event.shiftKey && document.activeElement === first) {
          event.preventDefault();
          last?.focus();
        } else if (!event.shiftKey && document.activeElement === last) {
          event.preventDefault();
          first?.focus();
        }
      }
    };

    document.addEventListener('keydown', handleKeyDown);
    return () => document.removeEventListener('keydown', handleKeyDown);
  }, [open, isBusy, onClose]);

  if (!open) {
    return null;
  }

  const handleConfirm = async () => {
    if (isBusy) {
      return;
    }
    setSubmitting(true);
    try {
      await onConfirm();
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 backdrop-blur-sm p-4"
      onClick={(event) => {
        if (event.target === event.currentTarget && !isBusy) {
          onClose();
        }
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby={titleId}
        aria-describedby={descriptionId}
        aria-busy={isBusy}
        data-variant={variant}
        className="w-full max-w-md rounded-xl border border-line bg-elevated p-6 text-foreground shadow-xl"
      >
        <div className="flex items-start justify-between mb-4">
          <span
            className={`w-10 h-10 rounded-xl grid place-items-center ${
              isDanger ? 'bg-danger-soft text-danger' : 'bg-brand-soft text-brand-ink'
            }`}
          >
            <Icon size={20} aria-hidden="true" />
          </span>
          <button
            type="button"
            onClick={onClose}
            disabled={isBusy}
            aria-label="Close confirmation dialog"
            className="icon-button"
          >
            <X size={18} aria-hidden="true" />
          </button>
        </div>

        <h2 id={titleId} className="text-lg font-semibold">
          {title}
        </h2>
        <p id={descriptionId} className="mt-2 text-sm text-muted leading-relaxed">
          {description}
        </p>

        <div className="mt-6 flex justify-end gap-3">
          <button
            ref={cancelRef}
            type="button"
            onClick={onClose}
            disabled={isBusy}
            className="studio-button"
          >
            {cancelLabel}
          </button>
          <button
            type="button"
            onClick={handleConfirm}
            disabled={isBusy}
            className={
              isDanger
                ? 'inline-flex items-center justify-center gap-2 rounded-lg bg-red-600 px-4 py-2 text-xs font-semibold text-white hover:bg-red-700 disabled:opacity-50'
                : 'studio-button primary'
            }
          >
            {isBusy && <Loader2 size={14} className="animate-spin" aria-hidden="true" />}
            {isBusy ? 'Working' : confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
}
