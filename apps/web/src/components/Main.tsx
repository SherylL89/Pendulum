export default function Main({ children }: { children: React.ReactNode }) {
  return (
    <main id="main-content" tabIndex={-1} className="flex-1 min-w-0 w-full max-w-7xl px-4 py-5 sm:p-6 lg:p-8">
      {children}
    </main>
  );
}
