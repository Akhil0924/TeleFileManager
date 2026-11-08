import React, { useEffect, useState } from 'react';

/**
 * Global Glossy Tooltip Manager.
 *
 * Automatically intercepts any element with a `title` (or `data-glossy-title`)
 * attribute on hover/focus, suppresses the browser's default plain black
 * rectangular tooltip, and renders a floating glossy glass tooltip with
 * rounded corners and a specular top sheen.
 */
export default function GlossyTooltip() {
  const [tooltip, setTooltip] = useState(null);

  useEffect(() => {
    const findTooltipTarget = (node) => {
      let el = node;
      while (el && el !== document.body && el !== document.documentElement) {
        if (el.nodeType === 1) {
          const nativeTitle = el.getAttribute('title');
          if (nativeTitle && nativeTitle.trim()) {
            el.setAttribute('data-glossy-title', nativeTitle.trim());
            el.removeAttribute('title');
          }
          const glossyText = el.getAttribute('data-glossy-title');
          if (glossyText) {
            return { el, text: glossyText };
          }
        }
        el = el.parentElement;
      }
      return null;
    };

    const showForTarget = (targetInfo) => {
      if (!targetInfo) {
        setTooltip(null);
        return;
      }
      const rect = targetInfo.el.getBoundingClientRect();
      if (rect.width === 0 && rect.height === 0) {
        setTooltip(null);
        return;
      }
      const viewportW = window.innerWidth || 1024;
      const viewportH = window.innerHeight || 768;

      const centerX = Math.min(
        Math.max(rect.left + rect.width / 2, 140),
        viewportW - 140
      );
      const placeBelow = rect.top < 72 && viewportH - rect.bottom > 72;
      const anchorY = placeBelow ? rect.bottom + 10 : rect.top - 10;

      setTooltip({
        text: targetInfo.text,
        x: centerX,
        y: anchorY,
        placeBelow,
      });
    };

    const handlePointerOver = (e) => {
      // Skip touch events on mobile so taps don't leave sticky hover tooltips
      if (e.pointerType === 'touch') return;
      const found = findTooltipTarget(e.target);
      showForTarget(found);
    };

    const handlePointerOut = (e) => {
      if (!e.relatedTarget) {
        setTooltip(null);
        return;
      }
      const nextTarget = findTooltipTarget(e.relatedTarget);
      if (!nextTarget) {
        setTooltip(null);
      }
    };

    const handleScrollOrDown = () => {
      setTooltip(null);
    };

    document.addEventListener('pointerover', handlePointerOver, true);
    document.addEventListener('pointerout', handlePointerOut, true);
    document.addEventListener('pointerdown', handleScrollOrDown, true);
    window.addEventListener('scroll', handleScrollOrDown, true);

    return () => {
      document.removeEventListener('pointerover', handlePointerOver, true);
      document.removeEventListener('pointerout', handlePointerOut, true);
      document.removeEventListener('pointerdown', handleScrollOrDown, true);
      window.removeEventListener('scroll', handleScrollOrDown, true);
    };
  }, []);

  if (!tooltip || !tooltip.text) return null;

  return (
    <div
      role="tooltip"
      style={{
        left: `${tooltip.x}px`,
        top: `${tooltip.y}px`,
        transform: tooltip.placeBelow
          ? 'translate(-50%, 0)'
          : 'translate(-50%, -100%)',
      }}
      className="fixed z-[100] pointer-events-none max-w-xs sm:max-w-md px-3.5 py-2 rounded-2xl glossy-tooltip text-xs font-medium text-white leading-snug break-words transition-opacity duration-150"
    >
      <span className="relative z-10 drop-shadow-xs">{tooltip.text}</span>
    </div>
  );
}
