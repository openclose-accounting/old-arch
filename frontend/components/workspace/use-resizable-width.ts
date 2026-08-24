"use client";

import { useEffect, useRef, useState } from "react";

// Shared by every drag-to-resize side panel (`NavSheet`, `CaseDataFileList`)
// so the pointer-tracking logic exists in exactly one place, including its
// one subtlety: listening on `window` rather than the handle element itself,
// because the pointer regularly leaves a 1px-wide target mid-drag — a
// handler scoped to the handle would drop the drag the moment that happens.
//
// Reads relative movement (`e.movementX`), not absolute position, so a panel
// works the same whether it happens to sit at the left edge of the screen or
// not — nothing here assumes which side of the layout it is on.
export function useResizableWidth(defaultWidth: number, min: number, max: number) {
  const [width, setWidth] = useState(defaultWidth);
  const resizing = useRef(false);

  useEffect(() => {
    function onPointerMove(e: PointerEvent) {
      if (!resizing.current) return;
      setWidth((w) => Math.min(max, Math.max(min, w + e.movementX)));
    }
    function onPointerUp() {
      resizing.current = false;
      document.body.style.cursor = "";
      document.body.style.userSelect = "";
    }
    window.addEventListener("pointermove", onPointerMove);
    window.addEventListener("pointerup", onPointerUp);
    return () => {
      window.removeEventListener("pointermove", onPointerMove);
      window.removeEventListener("pointerup", onPointerUp);
    };
  }, [min, max]);

  function onHandlePointerDown(e: React.PointerEvent) {
    e.preventDefault();
    resizing.current = true;
    document.body.style.cursor = "col-resize";
    document.body.style.userSelect = "none";
  }

  return { width, onHandlePointerDown };
}
