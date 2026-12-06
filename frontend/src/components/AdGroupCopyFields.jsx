const inputClass =
    'w-full px-4 py-2 border border-line-strong rounded-lg focus:ring-2 focus:ring-amber-500';

export function AdGroupCopyFields({
    bodies,
    headlines,
    description,
    onChange,
    idPrefix = 'creativeData',
    errors = [],
}) {
    const invalid = (field) =>
        errors.some((error) => error.field === `${idPrefix}.${field}`);

    return (
        <div className="space-y-4">
            {['bodies', 'headlines'].map((field) => {
                const values = field === 'bodies' ? bodies : headlines;
                const label = field === 'bodies' ? 'Primary text' : 'Headlines';
                const singular = field === 'bodies' ? 'primary text' : 'headline';
                return (
                    <div
                        key={field}
                        id={`${idPrefix}.${field}`}
                        tabIndex={-1}
                        className="space-y-3"
                    >
                        <div className="flex justify-between items-center">
                            <h3 className="font-medium">{label} *</h3>
                            <button
                                type="button"
                                onClick={() => onChange(field, [...values, ''])}
                                disabled={values.length >= 3}
                                className="text-sm text-brand-ink disabled:opacity-40"
                            >
                                Add {singular}
                            </button>
                        </div>
                        {values.map((text, index) => (
                            <div key={index} className="flex gap-2">
                                {field === 'bodies' ? (
                                    <textarea
                                        aria-label={`Primary text ${index + 1}`}
                                        aria-invalid={invalid(field)}
                                        className={inputClass}
                                        rows={3}
                                        value={text}
                                        onChange={(event) =>
                                            onChange(
                                                field,
                                                values.map((value, i) =>
                                                    i === index ? event.target.value : value,
                                                ),
                                            )
                                        }
                                    />
                                ) : (
                                    <input
                                        aria-label={`Headline ${index + 1}`}
                                        aria-invalid={invalid(field)}
                                        className={inputClass}
                                        value={text}
                                        onChange={(event) =>
                                            onChange(
                                                field,
                                                values.map((value, i) =>
                                                    i === index ? event.target.value : value,
                                                ),
                                            )
                                        }
                                    />
                                )}
                                {values.length > 1 && (
                                    <button
                                        type="button"
                                        aria-label={`Remove ${field} ${index + 1}`}
                                        onClick={() =>
                                            onChange(
                                                field,
                                                values.filter((_, i) => i !== index),
                                            )
                                        }
                                        className="px-2 text-danger"
                                    >
                                        ×
                                    </button>
                                )}
                            </div>
                        ))}
                    </div>
                );
            })}
            <div>
                <label
                    htmlFor={`${idPrefix}.description`}
                    className="block text-sm font-medium mb-2"
                >
                    Description
                </label>
                <input
                    id={`${idPrefix}.description`}
                    value={description}
                    onChange={(event) => onChange('description', event.target.value)}
                    className={inputClass}
                />
            </div>
        </div>
    );
}
