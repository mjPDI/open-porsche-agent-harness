import { useState } from "react";
import type { GateInfo } from "../api/types";
import "./GatePanel.css";

interface GatePanelProps {
  gate: GateInfo;
  onSubmit: (option: string, message?: string) => void;
  disabled?: boolean;
  isPending?: boolean;
}

export default function GatePanel({
  gate,
  onSubmit,
  disabled = false,
  isPending = false,
}: GatePanelProps) {
  const [inputValues, setInputValues] = useState<Record<string, string>>({});
  const isDisabled = disabled || isPending;

  const handleOptionClick = (optionValue: string, requiresInput: boolean) => {
    if (requiresInput) {
      const msg = inputValues[optionValue]?.trim();
      if (!msg) return;
      onSubmit(optionValue, msg);
    } else {
      onSubmit(optionValue);
    }
  };

  return (
    <div className="gate-panel">
      <p className="gate-prompt">{gate.prompt}</p>
      <div className="gate-options">
        {gate.options.map((opt) => (
          <div key={opt.value} className="gate-option">
            {opt.requires_input && (
              <div className="gate-option-input">
                <textarea
                  placeholder={`Message for "${opt.label}"…`}
                  rows={2}
                  value={inputValues[opt.value] ?? ""}
                  onChange={(e) =>
                    setInputValues((prev) => ({
                      ...prev,
                      [opt.value]: e.target.value,
                    }))
                  }
                  disabled={isDisabled}
                />
              </div>
            )}
            <button
              type="button"
              disabled={
                isDisabled ||
                (opt.requires_input && !inputValues[opt.value]?.trim())
              }
              onClick={() => handleOptionClick(opt.value, opt.requires_input)}
            >
              {opt.label}
            </button>
          </div>
        ))}
      </div>
    </div>
  );
}
