import LabelWithTooltip from './LabelWithTooltip';
import Tooltip from './Tooltip';

// The look every text, number and select field on the Configuration page shares
export const fieldClasses =
  'mt-1 block w-full rounded-md border-gray-300 shadow-xs focus:border-purple-500 focus:ring-purple-500 sm:text-sm ' +
  'text-gray-900 bg-white dark:bg-gray-700 dark:border-gray-600 dark:text-white ' +
  'disabled:cursor-not-allowed disabled:bg-gray-100 disabled:text-gray-500 dark:disabled:bg-gray-800 dark:disabled:text-gray-400';

const checkboxClasses =
  'rounded-sm border-gray-300 text-purple-600 shadow-xs focus:border-purple-500 focus:ring-purple-500 ' +
  'dark:border-gray-600 dark:bg-gray-700 disabled:cursor-not-allowed disabled:opacity-60';

// Names the environment variable that sets a setting, which makes the field read-only
export const SetByVariable = ({ variable }) =>
  variable ? (
    <p className="mt-1 text-xs text-amber-700 dark:text-amber-300">
      Set by the {variable} environment variable. Change it there.
    </p>
  ) : null;

export const TextField = ({ label, tooltip, value, onChange, variable, type = 'text', placeholder, disabled }) => (
  <div>
    <LabelWithTooltip label={label} tooltip={tooltip} />
    <input
      type={type}
      value={value ?? ''}
      onChange={(e) => onChange(e.target.value)}
      disabled={disabled || Boolean(variable)}
      placeholder={placeholder}
      className={fieldClasses}
    />
    <SetByVariable variable={variable} />
  </div>
);

export const NumberField = ({ label, tooltip, value, onChange, variable, min, max, disabled }) => (
  <div>
    <LabelWithTooltip label={label} tooltip={tooltip} />
    <input
      type="number"
      value={value ?? ''}
      min={min}
      max={max}
      onChange={(e) => onChange(e.target.value === '' ? null : Number(e.target.value))}
      disabled={disabled || Boolean(variable)}
      className={fieldClasses}
    />
    <SetByVariable variable={variable} />
  </div>
);

// options: [[value, text], ...]
export const SelectField = ({ label, tooltip, value, onChange, variable, options }) => (
  <div>
    <LabelWithTooltip label={label} tooltip={tooltip} />
    <select
      value={value ?? ''}
      onChange={(e) => onChange(e.target.value)}
      disabled={Boolean(variable)}
      className={fieldClasses}
    >
      {options.map(([optionValue, text]) => (
        <option key={optionValue} value={optionValue}>{text}</option>
      ))}
    </select>
    <SetByVariable variable={variable} />
  </div>
);

export const CheckboxField = ({ label, tooltip, checked, onChange, variable, disabled }) => (
  <div>
    <label className="inline-flex items-center">
      <input
        type="checkbox"
        checked={Boolean(checked)}
        onChange={(e) => onChange(e.target.checked)}
        disabled={disabled || Boolean(variable)}
        className={checkboxClasses}
      />
      <span className="ml-2 text-sm text-gray-700 dark:text-gray-300">{label}</span>
      {tooltip && <Tooltip text={tooltip} />}
    </label>
    <SetByVariable variable={variable} />
  </div>
);

// A Discord embed color: stored as a decimal number, shown as a color picker and its hex code
export const ColorField = ({ label, tooltip, value, onChange }) => {
  const hex = `#${Number(value || 0).toString(16).padStart(6, '0')}`;
  return (
    <div>
      <LabelWithTooltip label={label} tooltip={tooltip} />
      <div className="mt-1 flex items-center gap-3">
        <input
          type="color"
          value={hex}
          onChange={(e) => onChange(parseInt(e.target.value.slice(1), 16))}
          className="h-9 w-14 cursor-pointer rounded-sm border border-gray-300 bg-white p-1 dark:border-gray-600 dark:bg-gray-700"
        />
        <span className="font-mono text-sm text-gray-700 dark:text-gray-300">{hex.toUpperCase()}</span>
      </div>
    </div>
  );
};

export const Section = ({ title, description, children }) => (
  <section className="space-y-4">
    {(title || description) && (
      <div>
        {title && <h3 className="text-base font-semibold text-gray-900 dark:text-white">{title}</h3>}
        {description && <p className="mt-1 text-sm text-gray-600 dark:text-gray-400">{description}</p>}
      </div>
    )}
    {children}
  </section>
);

export const Card = ({ title, children, actions }) => (
  <div className="rounded-lg border border-gray-200 p-4 dark:border-gray-700">
    <div className="mb-3 flex items-center justify-between gap-4">
      <h3 className="text-base font-semibold text-gray-900 dark:text-white">{title}</h3>
      {actions}
    </div>
    {children}
  </div>
);

export const SecondaryButton = ({ onClick, children, disabled }) => (
  <button
    type="button"
    onClick={onClick}
    disabled={disabled}
    className="inline-flex items-center rounded-md border border-gray-300 bg-white px-3 py-1.5 text-sm font-medium text-gray-700 shadow-xs hover:bg-gray-50 disabled:opacity-50 dark:border-gray-600 dark:bg-gray-700 dark:text-gray-200 dark:hover:bg-gray-600"
  >
    {children}
  </button>
);

export const Notice = ({ tone = 'info', children }) => {
  const tones = {
    info: 'border-blue-200 bg-blue-50 text-blue-800 dark:border-blue-800 dark:bg-blue-900/20 dark:text-blue-300',
    warning: 'border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-800 dark:bg-amber-900/20 dark:text-amber-300',
  };
  return <div className={`rounded-md border p-3 text-sm ${tones[tone]}`}>{children}</div>;
};
