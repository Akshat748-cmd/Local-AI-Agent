export function AgentBrandIcon({
  size = "md",
  className = "",
}: {
  size?: "sm" | "md" | "lg" | "hero";
  className?: string;
}) {
  const boxClasses =
    size === "hero"
      ? "h-[clamp(2.75rem,5.5vh,3.75rem)] w-[clamp(2.75rem,5.5vh,3.75rem)] rounded-[15px]"
      : size === "lg"
        ? "h-16 w-16 rounded-[18px]"
        : size === "sm"
          ? "h-8 w-8 rounded-[10px]"
          : "h-9 w-9 rounded-[11px]";

  const svgClasses =
    size === "hero"
      ? "h-[clamp(1.375rem,2.8vh,1.875rem)] w-[clamp(1.375rem,2.8vh,1.875rem)]"
      : size === "lg"
        ? "h-8 w-8"
        : size === "sm"
          ? "h-4 w-4"
          : "h-5 w-5";

  return (
    <div
      className={`relative flex shrink-0 items-center justify-center border border-white/15 bg-gradient-to-br from-[#2B224B] via-[#1B1730] to-[#12101D] shadow-[0_8px_28px_rgba(112,71,235,0.35),inset_0_1px_0_rgba(255,255,255,0.16)] ${boxClasses} ${className}`}
      aria-hidden="true"
    >
      <svg
        viewBox="0 0 24 24"
        fill="none"
        className={svgClasses}
        xmlns="http://www.w3.org/2000/svg"
      >
        <defs>
          <linearGradient
            id="agent-sparkle-grad"
            x1="4"
            y1="3"
            x2="20"
            y2="21"
            gradientUnits="userSpaceOnUse"
          >
            <stop offset="0%" stopColor="#E9D5FF" />
            <stop offset="50%" stopColor="#A78BFA" />
            <stop offset="100%" stopColor="#7C3AED" />
          </linearGradient>
        </defs>
        <path
          d="M12 2.5C12.7 7.6 16.4 11.3 21.5 12C16.4 12.7 12.7 16.4 12 21.5C11.3 16.4 7.6 12.7 2.5 12C7.6 11.3 11.3 7.6 12 2.5Z"
          fill="url(#agent-sparkle-grad)"
        />
      </svg>
    </div>
  );
}
