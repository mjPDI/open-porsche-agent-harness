import { useCallback, useEffect, useRef, useState } from "react";
import type { SkillSummary } from "../api/types";
import "./SlashCommandMenu.css";

interface SlashCommandMenuProps {
  skills: SkillSummary[];
  filter: string;
  onSelect: (skillName: string) => void;
  onDismiss: () => void;
  visible: boolean;
}

export default function SlashCommandMenu({
  skills,
  filter,
  onSelect,
  onDismiss,
  visible,
}: SlashCommandMenuProps) {
  const [activeIndex, setActiveIndex] = useState(0);
  const listRef = useRef<HTMLUListElement>(null);
  const lastFilterRef = useRef(filter);

  const filtered = skills.filter(
    (s) =>
      s.name.toLowerCase().includes(filter.toLowerCase()) ||
      s.description.toLowerCase().includes(filter.toLowerCase()),
  );

  // Reset active index when filter changes
  useEffect(() => {
    if (lastFilterRef.current !== filter) {
      lastFilterRef.current = filter;
      setActiveIndex(0);
    }
  }, [filter]);

  // Scroll active item into view
  useEffect(() => {
    if (!listRef.current) return;
    const active = listRef.current.children[activeIndex] as
      | HTMLElement
      | undefined;
    active?.scrollIntoView({ block: "nearest" });
  }, [activeIndex]);

  const handleKeyDown = useCallback(
    (e: KeyboardEvent) => {
      if (e.key === "ArrowDown") {
        e.preventDefault();
        setActiveIndex((i) => (i + 1) % filtered.length);
      } else if (e.key === "ArrowUp") {
        e.preventDefault();
        setActiveIndex((i) => (i - 1 + filtered.length) % filtered.length);
      } else if (e.key === "Enter") {
        e.preventDefault();
        if (filtered[activeIndex]) {
          onSelect(filtered[activeIndex].name);
        }
      } else if (e.key === "Escape") {
        e.preventDefault();
        onDismiss();
      }
    },
    [filtered, activeIndex, onSelect, onDismiss],
  );

  useEffect(() => {
    if (!visible) return;
    document.addEventListener("keydown", handleKeyDown);
    return () => document.removeEventListener("keydown", handleKeyDown);
  }, [visible, handleKeyDown]);

  if (!visible || filtered.length === 0) return null;

  return (
    <div
      className="slash-command-menu"
      role="listbox"
      aria-label="Slash commands"
    >
      <ul ref={listRef}>
        {filtered.map((skill, index) => (
          <li
            key={skill.name}
            role="option"
            aria-selected={index === activeIndex}
            className={
              index === activeIndex
                ? "slash-command-item active"
                : "slash-command-item"
            }
            onMouseEnter={() => setActiveIndex(index)}
            onMouseDown={(e) => {
              e.preventDefault(); // prevent textarea blur
              onSelect(skill.name);
            }}
          >
            <span className="slash-command-name">/{skill.name}</span>
            <span className="slash-command-desc">{skill.description}</span>
          </li>
        ))}
      </ul>
    </div>
  );
}
