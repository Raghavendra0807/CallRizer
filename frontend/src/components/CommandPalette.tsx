import { useEffect, useMemo, useRef, useState } from 'react';
import { SearchIcon } from './Icons';

export interface CommandItem {
  id: string;
  label: string;
  shortcut?: string;
  keywords?: string;
  run: () => void;
}

interface CommandPaletteProps {
  isOpen: boolean;
  onClose: () => void;
  commands: CommandItem[];
}

export function CommandPalette({ isOpen, onClose, commands }: CommandPaletteProps) {
  const [query, setQuery] = useState('');
  const [selected, setSelected] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!isOpen) {
      setQuery('');
      setSelected(0);
      return;
    }
    window.setTimeout(() => inputRef.current?.focus(), 0);
  }, [isOpen]);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return commands;
    return commands.filter(
      (c) =>
        c.label.toLowerCase().includes(q) ||
        (c.keywords && c.keywords.toLowerCase().includes(q))
    );
  }, [commands, query]);

  useEffect(() => {
    setSelected(0);
  }, [query]);

  if (!isOpen) return null;

  return (
    <div
      className="cmd-overlay"
      role="dialog"
      aria-modal="true"
      aria-label="Command palette"
      onClick={(e) => {
        if (e.target === e.currentTarget) onClose();
      }}
    >
      <div className="cmd-dialog">
        <div className="cmd-input-row">
          <SearchIcon size={16} style={{ color: '#8ea092' }} />
          <input
            ref={inputRef}
            id="command-palette-search"
            name="command-palette-search"
            type="search"
            aria-label="Search commands"
            placeholder="Jump to a view or run an action..."
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                onClose();
              } else if (e.key === 'ArrowDown') {
                e.preventDefault();
                setSelected((prev) => (prev + 1) % Math.max(1, filtered.length));
              } else if (e.key === 'ArrowUp') {
                e.preventDefault();
                setSelected((prev) => (prev - 1 + Math.max(1, filtered.length)) % Math.max(1, filtered.length));
              } else if (e.key === 'Enter' && filtered[selected]) {
                e.preventDefault();
                filtered[selected].run();
                onClose();
              }
            }}
          />
          <span className="cmd-kbd">Esc</span>
        </div>
        <div className="cmd-list" role="listbox">
          {filtered.length === 0 ? (
            <p className="helper-copy" style={{ padding: '18px', textAlign: 'center' }}>
              No matching commands.
            </p>
          ) : (
            filtered.map((cmd, idx) => (
              <button
                key={cmd.id}
                type="button"
                role="option"
                aria-selected={idx === selected}
                className={`cmd-item ${idx === selected ? 'selected' : ''}`}
                onMouseEnter={() => setSelected(idx)}
                onClick={() => {
                  cmd.run();
                  onClose();
                }}
              >
                <span>{cmd.label}</span>
                {cmd.shortcut && <small>{cmd.shortcut}</small>}
              </button>
            ))
          )}
        </div>
      </div>
    </div>
  );
}
