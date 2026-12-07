import { useState } from 'react';
import { Check, Monitor, Moon, Sun } from 'lucide-react';
import type { Project } from './api';
import { MODES, PALETTES, useAppearance } from './appearance';
import type { Palette } from './appearance';
import { Dialog, ProjectForm } from './Dialogs';

const MODE_OPTIONS = {
  system: { label: 'System', icon: Monitor },
  light: { label: 'Light', icon: Sun },
  dark: { label: 'Dark', icon: Moon },
} as const;

export function Settings({ project, close, onProjectSaved }: {
  project: Project | null; close: () => void; onProjectSaved: (project: Project) => void;
}) {
  const [section, setSection] = useState<'appearance' | 'project'>('appearance');
  const { mode, palette, colorMode, setMode, setPalette } = useAppearance();

  return <Dialog title="Settings" close={close}>
    {project && <div className="settings-nav">
      <div className="segmented" role="group" aria-label="Settings sections">
        <button aria-pressed={section === 'appearance'} className={section === 'appearance' ? 'active' : ''}
          onClick={() => setSection('appearance')}>Appearance</button>
        <button aria-pressed={section === 'project'} className={section === 'project' ? 'active' : ''}
          onClick={() => setSection('project')}>Project</button>
      </div>
    </div>}
    {section === 'project' && project ? <ProjectForm project={project} done={onProjectSaved} /> :
      <div className="appearance-settings">
        <fieldset>
          <legend>Theme</legend>
          <div className="theme-options">
            {MODES.map(value => {
              const { label, icon: Icon } = MODE_OPTIONS[value];
              return <label className="appearance-option" key={value}>
                <input type="radio" name="appearance-mode" checked={value === mode} onChange={() => setMode(value)} />
                <span className="appearance-tile"><Icon size={17} aria-hidden="true" />{label}
                  <Check className="theme-check" size={15} aria-hidden="true" /></span>
              </label>;
            })}
          </div>
          <p className="muted small" aria-live="polite">{mode === 'system'
            ? `Following your device appearance (${colorMode}).`
            : 'System follows your device appearance.'}</p>
        </fieldset>
        <fieldset>
          <legend>Color palette</legend>
          <div className="palette-options">
            {(Object.keys(PALETTES) as Palette[]).map(value => <label className="appearance-option" key={value}>
              <input type="radio" name="appearance-palette" checked={value === palette} onChange={() => setPalette(value)} />
              <span className="appearance-tile">
                <span data-palette={value} className="palette-preview" aria-hidden="true"><i /><i /><i /></span>
                <span>{PALETTES[value]}</span>
                <Check className="theme-check" size={15} aria-hidden="true" />
              </span>
            </label>)}
          </div>
        </fieldset>
        <p className="muted small">Appearance applies to every project in this browser.</p>
      </div>}
  </Dialog>;
}
