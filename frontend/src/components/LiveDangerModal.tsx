import React, { useEffect, useRef, useState } from "react";
import { AlertOctagon, X } from "lucide-react";

export function LiveDangerModal({
  isOpen,
  defaultBudgetUsd,
  onCancel,
  onConfirm,
}: {
  isOpen: boolean;
  defaultBudgetUsd: number;
  onCancel: () => void;
  onConfirm: (budgetUsd: number) => void;
}): React.JSX.Element | null {
  const [budgetInput, setBudgetInput] = useState(String(defaultBudgetUsd > 0 ? defaultBudgetUsd : 1.0));
  const [confirmPhrase, setConfirmPhrase] = useState("");
  const onCancelRef = useRef(onCancel);
  onCancelRef.current = onCancel;

  useEffect(() => {
    if (!isOpen) {
      return;
    }
    setBudgetInput(String(defaultBudgetUsd > 0 ? defaultBudgetUsd : 1.0));
    setConfirmPhrase("");
  }, [isOpen, defaultBudgetUsd]);

  useEffect(() => {
    if (!isOpen) {
      return;
    }
    function handleKeyDown(e: KeyboardEvent): void {
      if (e.key === "Escape") {
        onCancelRef.current();
      }
    }
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen]);

  if (!isOpen) {
    return null;
  }

  const parsedBudget = Number.parseFloat(budgetInput);
  const budgetValid = Number.isFinite(parsedBudget) && parsedBudget > 0;
  const phraseValid = confirmPhrase.trim() === "CONFIRM LIVE";
  const canConfirm = budgetValid && phraseValid;

  return (
    <div
      data-testid="live-danger-modal"
      role="dialog"
      aria-modal="true"
      aria-labelledby="live-danger-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 p-4"
    >
      <div className="w-full max-w-md rounded-lg border-2 border-[var(--accent-danger)] bg-[var(--bg-surface-1)] p-6 shadow-2xl">
        <div className="mb-3 flex items-start justify-between gap-3">
          <div className="flex items-center gap-2 text-[var(--accent-danger)]">
            <AlertOctagon className="h-5 w-5 shrink-0" aria-hidden="true" />
            <h2 id="live-danger-title" className="text-base font-bold">
              Confirm Non-Mock LIVE Execution
            </h2>
          </div>
          <button
            type="button"
            data-testid="live-danger-close"
            aria-label="Close Live Confirmation Modal"
            onClick={onCancel}
            className="rounded p-1 text-[var(--text-secondary)] hover:bg-[var(--bg-surface-3)]"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <p className="mb-4 text-xs text-[var(--text-secondary)]">
          Switching out of <span className="font-mono-tech font-semibold">MOCK</span> mode dispatches
          real model/sandbox execution (<code className="font-mono-tech">confirm_live=true</code>)
          and consumes metered API or GPU resources bounded by your UTC daily cap.
        </p>

        <div className="space-y-3">
          <div>
            <label
              htmlFor="live-budget-input"
              className="mb-1 block text-xs font-medium text-[var(--text-primary)]"
            >
              Run Budget Cap (USD, strictly &gt; 0)
            </label>
            <input
              id="live-budget-input"
              data-testid="live-budget-input"
              aria-label="Run Budget Cap USD"
              type="number"
              min="0.01"
              step="0.1"
              value={budgetInput}
              onChange={(e) => setBudgetInput(e.target.value)}
              className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-3 py-2 font-mono-tech text-sm text-[var(--text-primary)]"
            />
          </div>

          <div>
            <label
              htmlFor="live-confirm-text-input"
              className="mb-1 block text-xs font-medium text-[var(--text-primary)]"
            >
              Type <code className="font-mono-tech text-[var(--accent-danger)]">CONFIRM LIVE</code>{" "}
              to arm live mode
            </label>
            <input
              id="live-confirm-text-input"
              data-testid="live-confirm-text-input"
              aria-label="Type CONFIRM LIVE"
              type="text"
              value={confirmPhrase}
              onChange={(e) => setConfirmPhrase(e.target.value)}
              placeholder="CONFIRM LIVE"
              className="w-full rounded border border-[var(--border-strong)] bg-[var(--bg-surface-2)] px-3 py-2 font-mono-tech text-sm text-[var(--text-primary)]"
            />
          </div>
        </div>

        <div className="mt-5 flex justify-end gap-2">
          <button
            type="button"
            data-testid="live-confirm-cancel"
            aria-label="Keep Mock Mode"
            onClick={onCancel}
            className="rounded border border-[var(--border-strong)] px-3 py-1.5 text-xs font-medium text-[var(--text-secondary)] hover:bg-[var(--bg-surface-3)]"
          >
            Cancel (Stay Mock)
          </button>
          <button
            type="button"
            data-testid="live-confirm-submit"
            aria-label="Arm Live Execution Mode"
            disabled={!canConfirm}
            onClick={() => {
              if (canConfirm) {
                onConfirm(parsedBudget);
              }
            }}
            className="rounded bg-[var(--accent-danger)] px-3 py-1.5 text-xs font-semibold text-white transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-40"
          >
            Enable LIVE Mode
          </button>
        </div>
      </div>
    </div>
  );
}
