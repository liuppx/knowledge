import { useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { Check } from "lucide-react";

type Option = { value: string; label: string; disabled: boolean };
type MenuPosition = { top: number; left: number; width: number; maxHeight: number };
type OpenSelect = { element: HTMLSelectElement; label: string; options: Option[]; selectedValue: string; position: MenuPosition };

function positionFor(select: HTMLSelectElement): MenuPosition {
  const bounds = select.getBoundingClientRect();
  const gutter = 8;
  const left = Math.max(gutter, Math.min(bounds.left, window.innerWidth - bounds.width - gutter));
  const top = bounds.bottom + 4;
  return {
    top,
    left,
    width: Math.min(Math.max(bounds.width, 180), window.innerWidth - gutter * 2),
    maxHeight: Math.max(120, Math.min(360, window.innerHeight - top - gutter)),
  };
}

function labelFor(select: HTMLSelectElement): string {
  const explicitLabel = select.getAttribute("aria-label");
  if (explicitLabel) return explicitLabel;
  const labels = Array.from(select.labels ?? []).map((label) => label.textContent?.trim()).filter(Boolean);
  return labels.join(" ") || "选择一项";
}

export function SelectSheetController() {
  const [openSelect, setOpenSelect] = useState<OpenSelect | null>(null);
  const menuRef = useRef<HTMLElement>(null);

  function closeMenu(restoreFocus = false) {
    const trigger = openSelect?.element;
    trigger?.setAttribute("aria-expanded", "false");
    setOpenSelect(null);
    if (restoreFocus) trigger?.focus();
  }

  useEffect(() => {
    function handlePointerDown(event: PointerEvent) {
      const target = event.target;
      if (target instanceof HTMLSelectElement && !target.disabled && !target.multiple) {
        event.preventDefault();
      } else if (openSelect && target instanceof Node && !menuRef.current?.contains(target)) {
        closeMenu();
      }
    }

    function openFromEvent(event: Event) {
      const target = event.target;
      if (!(target instanceof HTMLSelectElement) || target.disabled || target.multiple) return;
      if (openSelect?.element === target) {
        if (event.type === "keydown") return;
        closeMenu(true);
        return;
      }
      if (event.type === "keydown") {
        const keyEvent = event as KeyboardEvent;
        if (!["Enter", " ", "ArrowDown", "ArrowUp"].includes(keyEvent.key)) return;
        keyEvent.preventDefault();
      } else {
        event.preventDefault();
      }

      const options = Array.from(target.options).map((option) => ({
        value: option.value,
        label: option.label,
        disabled: option.disabled,
      }));
      openSelect?.element.setAttribute("aria-expanded", "false");
      target.setAttribute("aria-haspopup", "listbox");
      target.setAttribute("aria-expanded", "true");
      setOpenSelect({ element: target, label: labelFor(target), options, selectedValue: target.value, position: positionFor(target) });
    }

    document.addEventListener("pointerdown", handlePointerDown, true);
    document.addEventListener("click", openFromEvent, true);
    document.addEventListener("keydown", openFromEvent, true);
    return () => {
      document.removeEventListener("pointerdown", handlePointerDown, true);
      document.removeEventListener("click", openFromEvent, true);
      document.removeEventListener("keydown", openFromEvent, true);
    };
  }, [openSelect]);

  useEffect(() => {
    if (!openSelect) return;
    const activeSelect = openSelect;
    menuRef.current?.querySelector<HTMLElement>("[aria-selected='true']")?.focus();
    function handleKeyboard(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        closeMenu(true);
        return;
      }
      if (event.key === "Tab") {
        closeMenu();
        return;
      }
      const options = Array.from(menuRef.current?.querySelectorAll<HTMLButtonElement>(".select-menu-option:not(:disabled)") ?? []);
      const activeIndex = options.indexOf(document.activeElement as HTMLButtonElement);
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        const direction = event.key === "ArrowDown" ? 1 : -1;
        const nextIndex = activeIndex < 0 ? 0 : (activeIndex + direction + options.length) % options.length;
        options[nextIndex]?.focus();
      } else if (event.key === "Enter" && activeIndex >= 0) {
        event.preventDefault();
        options[activeIndex]?.click();
      }
    }
    document.addEventListener("keydown", handleKeyboard);
    return () => document.removeEventListener("keydown", handleKeyboard);
  }, [openSelect]);

  useEffect(() => {
    if (!openSelect) return;
    function updatePosition() {
      setOpenSelect((current) => current ? { ...current, position: positionFor(current.element) } : current);
    }
    window.addEventListener("resize", updatePosition);
    document.addEventListener("scroll", updatePosition, true);
    return () => {
      window.removeEventListener("resize", updatePosition);
      document.removeEventListener("scroll", updatePosition, true);
    };
  }, [openSelect?.element]);

  if (!openSelect) return null;
  const activeSelect = openSelect;

  function choose(value: string) {
    const setter = Object.getOwnPropertyDescriptor(HTMLSelectElement.prototype, "value")?.set;
    setter?.call(activeSelect.element, value);
    activeSelect.element.dispatchEvent(new Event("input", { bubbles: true }));
    activeSelect.element.dispatchEvent(new Event("change", { bubbles: true }));
    setOpenSelect(null);
    activeSelect.element.setAttribute("aria-expanded", "false");
    activeSelect.element.focus();
  }

  return createPortal(
    <section
      ref={menuRef}
      className="select-menu"
      role="listbox"
      aria-label={activeSelect.label}
      style={{ top: activeSelect.position.top, left: activeSelect.position.left, width: activeSelect.position.width, maxHeight: activeSelect.position.maxHeight }}
    >
      {activeSelect.options.map((option) => {
        const selected = option.value === activeSelect.selectedValue;
        return (
          <button
            key={option.value}
            type="button"
            role="option"
            aria-selected={selected}
            disabled={option.disabled}
            className="select-menu-option"
            onClick={() => choose(option.value)}
          >
            <span>{option.label}</span>
            {selected ? <Check size={17} aria-hidden="true" /> : null}
          </button>
        );
      })}
    </section>,
    document.body,
  );
}
