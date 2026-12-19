import React, { useEffect, useRef, useState } from "react";

/** Subscribe to the user's OS/browser reduced-motion preference. */
export function usePrefersReducedMotion(): boolean {
  const [reduced, setReduced] = useState<boolean>(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return false;
    }
    return window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  });

  useEffect(() => {
    if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
      return;
    }
    const mq = window.matchMedia("(prefers-reduced-motion: reduce)");
    const onChange = () => setReduced(mq.matches);
    mq.addEventListener("change", onChange);
    return () => mq.removeEventListener("change", onChange);
  }, []);

  return reduced;
}

interface RevealBlockProps {
  children: React.ReactNode;
  className?: string;
  delayMs?: number;
  distancePx?: number;
  durationMs?: number;
  scaleFrom?: number;
  immediate?: boolean;
}

/**
 * Progressive GPU-composited reveal on viewport entry.
 * Keeps layout intact (opacity + transform only) and respects prefers-reduced-motion.
 */
export function RevealBlock({
  children,
  className = "",
  delayMs = 0,
  distancePx = 18,
  durationMs = 680,
  scaleFrom = 1,
  immediate = false,
}: RevealBlockProps) {
  const ref = useRef<HTMLDivElement | null>(null);
  const reducedMotion = usePrefersReducedMotion();
  const [visible, setVisible] = useState<boolean>(() => reducedMotion);

  useEffect(() => {
    if (reducedMotion) {
      setVisible(true);
      return;
    }

    if (immediate) {
      const raf = window.requestAnimationFrame(() => setVisible(true));
      return () => window.cancelAnimationFrame(raf);
    }

    const node = ref.current;
    if (!node || typeof IntersectionObserver === "undefined") {
      setVisible(true);
      return;
    }

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          if (entry.isIntersecting) {
            setVisible(true);
            observer.disconnect();
            break;
          }
        }
      },
      { threshold: 0.1, rootMargin: "0px 0px -36px 0px" }
    );

    observer.observe(node);
    return () => observer.disconnect();
  }, [immediate, reducedMotion]);

  const style: React.CSSProperties = reducedMotion
    ? {}
    : {
        opacity: visible ? 1 : 0,
        transform: visible
          ? "translate3d(0, 0, 0) scale(1)"
          : `translate3d(0, ${distancePx}px, 0) scale(${scaleFrom})`,
        transitionProperty: "opacity, transform",
        transitionDuration: `${durationMs}ms`,
        transitionTimingFunction: "cubic-bezier(0.22, 1, 0.36, 1)",
        transitionDelay: visible ? `${delayMs}ms` : "0ms",
        willChange: visible ? "auto" : "opacity, transform",
      };

  return (
    <div ref={ref} style={style} className={`scroll-reveal-block ${className}`}>
      {children}
    </div>
  );
}

interface ParallaxLayerProps {
  children: React.ReactNode;
  className?: string;
  /** Maximum vertical shift in pixels (+/-), kept small to prevent layout overlap. */
  maxOffsetPx?: number;
}

/** Subtle rAF-throttled vertical scroll parallax without causing layout shifts. */
export function ParallaxLayer({
  children,
  className = "",
  maxOffsetPx = 10,
}: ParallaxLayerProps) {
  const ref = useRef<HTMLDivElement | null>(null);
  const reducedMotion = usePrefersReducedMotion();
  const [offsetY, setOffsetY] = useState(0);

  useEffect(() => {
    if (reducedMotion || typeof window === "undefined") {
      setOffsetY(0);
      return;
    }

    let rafId = 0;
    const update = () => {
      rafId = 0;
      const node = ref.current;
      if (!node) return;
      const rect = node.getBoundingClientRect();
      const vh = window.innerHeight || 1;
      const centerRatio = ((rect.top + rect.height / 2) - vh / 2) / vh;
      const clamped = Math.max(-1, Math.min(1, centerRatio));
      setOffsetY(Number((clamped * maxOffsetPx).toFixed(2)));
    };

    const onScroll = () => {
      if (!rafId) {
        rafId = window.requestAnimationFrame(update);
      }
    };

    update();
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", onScroll, { passive: true });
    return () => {
      if (rafId) window.cancelAnimationFrame(rafId);
      window.removeEventListener("scroll", onScroll);
      window.removeEventListener("resize", onScroll);
    };
  }, [maxOffsetPx, reducedMotion]);

  return (
    <div
      ref={ref}
      style={
        reducedMotion
          ? undefined
          : {
              transform: `translate3d(0, ${offsetY}px, 0)`,
              transition: "transform 120ms linear",
            }
      }
      className={className}
    >
      {children}
    </div>
  );
}
