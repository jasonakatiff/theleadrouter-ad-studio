import type { Vertical } from './types';

export interface VerticalsGridProps {
  verticals: readonly Vertical[];
  onSelectVertical: (vertical: Vertical) => void;
  onOpenCreateModal: () => void;
}

export function VerticalsDrawer({
  verticals,
  onSelectVertical,
  onOpenCreateModal,
}: VerticalsGridProps) {
  return (
    <div className="space-y-6">
      <div className="flex justify-between items-center">
        <div>
          <h2 className="text-2xl font-bold">Research Verticals</h2>
          <p className="text-secondary mt-1">Select a vertical to view and manage searches</p>
        </div>
        <button
          type="button"
          onClick={onOpenCreateModal}
          className="px-4 py-2 bg-brand text-white rounded-lg hover:bg-brand-hover shadow-sm"
        >
          + New Vertical
        </button>
      </div>

      {verticals.length === 0 ? (
        <div className="text-center py-16">
          <div className="max-w-md mx-auto">
            <h3 className="text-lg font-semibold text-foreground mb-2">No Verticals Yet</h3>
            <p className="text-secondary mb-4">
              Create verticals to organize your research by category (Legal, Fitness, E-commerce)
            </p>
            <button
              type="button"
              onClick={onOpenCreateModal}
              className="px-6 py-3 bg-brand text-white rounded-lg hover:bg-brand-hover"
            >
              Create Your First Vertical
            </button>
          </div>
        </div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {verticals.map((vertical) => (
            <button
              key={vertical.id}
              type="button"
              onClick={() => onSelectVertical(vertical)}
              className="bg-panel p-6 rounded-lg border-2 border-line shadow-sm hover:border-indigo-500 hover:shadow-md transition-all text-left"
            >
              <h3 className="font-semibold text-xl text-foreground mb-2">{vertical.name}</h3>
              {vertical.description && (
                <p className="text-secondary text-sm mb-4">{vertical.description}</p>
              )}
              <div className="flex items-center justify-between text-sm">
                <span className="text-muted">
                  Created{' '}
                  {vertical.created_at
                    ? new Date(vertical.created_at).toLocaleDateString()
                    : 'recently'}
                </span>
                <span className="text-highlight font-medium">View →</span>
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export interface CreateVerticalModalProps {
  open: boolean;
  name: string;
  description: string;
  onChangeName: (value: string) => void;
  onChangeDescription: (value: string) => void;
  onCancel: () => void;
  onCreate: () => void | Promise<void>;
}

export function CreateVerticalModal({
  open,
  name,
  description,
  onChangeName,
  onChangeDescription,
  onCancel,
  onCreate,
}: CreateVerticalModalProps) {
  if (!open) {
    return null;
  }

  return (
    <div
      className="fixed inset-0 bg-black/50 backdrop-blur-sm flex items-center justify-center z-50"
      role="dialog"
      aria-modal="true"
      aria-label="Add Vertical"
    >
      <div className="bg-panel rounded-lg p-6 max-w-md w-full mx-4 border border-line shadow-xl">
        <h3 className="text-lg font-semibold mb-4">Add Vertical</h3>
        <div className="space-y-4">
          <input
            type="text"
            value={name}
            onChange={(e) => onChangeName(e.target.value)}
            placeholder="Vertical name (e.g., Legal, Fitness)"
            className="w-full p-3 border border-line-strong rounded-lg focus:ring-2 focus:ring-indigo-500 outline-none"
            autoFocus
          />
          <textarea
            value={description}
            onChange={(e) => onChangeDescription(e.target.value)}
            placeholder="Description (optional)"
            className="w-full p-3 border border-line-strong rounded-lg focus:ring-2 focus:ring-indigo-500 outline-none"
            rows={3}
          />
        </div>
        <div className="flex gap-2 mt-6">
          <button
            type="button"
            onClick={onCancel}
            className="flex-1 px-4 py-2 border border-line-strong text-secondary rounded hover:bg-subtle"
          >
            Cancel
          </button>
          <button
            type="button"
            onClick={() => void onCreate()}
            className="flex-1 px-4 py-2 bg-brand text-white rounded hover:bg-brand-hover"
          >
            Create
          </button>
        </div>
      </div>
    </div>
  );
}
