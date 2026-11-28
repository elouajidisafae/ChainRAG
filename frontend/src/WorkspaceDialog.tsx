import { useLayoutEffect, useRef } from 'react';
import type { ReactNode } from 'react';

export function WorkspaceDialog({ label, busy, onClose, children }: {
  label: string;
  busy: boolean;
  onClose: () => void;
  children: ReactNode;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  useLayoutEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    const trigger = document.activeElement;
    dialog.showModal();
    return () => {
      dialog.close();
      if (trigger instanceof HTMLElement && trigger.isConnected) trigger.focus();
    };
  }, []);

  return <dialog ref={ref} className="workspace-dialog" aria-label={label} onCancel={event => {
    event.preventDefault();
    event.stopPropagation();
    if (!busy) onClose();
  }}>
    {children}
  </dialog>;
}
