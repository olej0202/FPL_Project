import { useState } from 'react';
import { Moon, Sun } from 'lucide-react';

export default function ThemeSwitch() {
  const [dark, setDark] = useState(() => document.documentElement.dataset.theme === 'dark');
  const Icon = dark ? Moon : Sun;

  function toggleTheme() {
    const theme = dark ? 'light' : 'dark';
    document.documentElement.dataset.theme = theme;
    const tint = document.querySelector('meta[name="theme-color"]');
    if (tint) tint.content = dark ? '#2f6f62' : '#101e25';
    setDark(!dark);
    try {
      localStorage.setItem('fpl_theme', theme);
    } catch {
      // Keep the switch usable for this session if storage is unavailable.
    }
  }

  return (
    <button type="button" className="theme-switch" role="switch" aria-checked={dark} onClick={toggleTheme}>
      <Icon size={17} aria-hidden="true" />
      Dark mode
      <span className="theme-switch__track" aria-hidden="true" />
    </button>
  );
}
