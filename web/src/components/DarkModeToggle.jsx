import { useState, useEffect } from 'react';
import { Icon } from './FontAwesomeIcon';

// The theme choices in the order the button steps through them
const THEMES = ['system', 'light', 'dark'];

const LABELS = {
  system: 'Theme: same as your system',
  light: 'Theme: light',
  dark: 'Theme: dark',
};

const ICONS = {
  system: 'circle-half-stroke',
  light: 'sun',
  dark: 'moon',
};

const COLORS = {
  system: 'text-blue-500 hover:text-blue-400',
  light: 'text-yellow-500 hover:text-yellow-400',
  dark: 'text-purple-400 hover:text-purple-300',
};

// The saved choice, or "system" when none is saved or the saved one is unknown
function savedTheme() {
  const saved = localStorage.getItem('theme');
  return THEMES.includes(saved) ? saved : 'system';
}

const DarkModeToggle = () => {
  const [theme, setTheme] = useState(savedTheme);

  useEffect(() => {
    localStorage.setItem('theme', theme);
    const systemDark = window.matchMedia('(prefers-color-scheme: dark)');
    const apply = () => {
      const dark = theme === 'dark' || (theme === 'system' && systemDark.matches);
      document.documentElement.classList.toggle('dark', dark);
    };
    apply();
    if (theme !== 'system') {
      return undefined;
    }
    systemDark.addEventListener('change', apply);
    return () => systemDark.removeEventListener('change', apply);
  }, [theme]);

  const next = THEMES[(THEMES.indexOf(theme) + 1) % THEMES.length];

  return (
    <button
      onClick={() => setTheme(next)}
      className={`p-2 rounded-lg transition-colors ${COLORS[theme]}`}
      title={`${LABELS[theme]}. Click for ${next === 'system' ? 'the system setting' : next}.`}
      aria-label={LABELS[theme]}
    >
      <Icon icon={ICONS[theme]} className="w-5 h-5" />
    </button>
  );
};

export default DarkModeToggle;
