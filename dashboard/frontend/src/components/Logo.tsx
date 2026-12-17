/** Brand mark: a protective shield carrying a rising valuation curve. */
export function Logo({ size = 34 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 40 40" role="img" aria-label="Actuarial Data Platform">
      <defs>
        <linearGradient id="shield" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0" stopColor="#3fc1b0" />
          <stop offset="1" stopColor="#1d7f86" />
        </linearGradient>
      </defs>
      <path d="M20 2.5 34.5 8v10.6c0 9.3-6.1 16.4-14.5 19-8.4-2.6-14.5-9.7-14.5-19V8L20 2.5Z" fill="url(#shield)" />
      <path d="M20 5.6 31.6 10v8.6c0 7.7-4.9 13.6-11.6 16-6.7-2.4-11.6-8.3-11.6-16V10L20 5.6Z"
        fill="none" stroke="#ffffff" strokeOpacity=".35" strokeWidth="1" />
      <path d="M11.5 24.5 16.5 19l4 3.5 8-9" fill="none" stroke="#ffffff" strokeWidth="2.6"
        strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="28.5" cy="13.5" r="2.2" fill="#ffffff" />
    </svg>
  );
}
