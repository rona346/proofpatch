type PlaceholderPageProps = {
  title: string;
  description: string;
};

export function PlaceholderPage({ title, description }: PlaceholderPageProps) {
  return (
    <section className="mx-auto max-w-5xl">
      <p className="font-mono text-xs font-semibold uppercase tracking-[0.18em] text-cyan-300">Coming soon</p>
      <h1 className="mt-4 text-4xl font-semibold tracking-tight text-white">{title}</h1>
      <p className="mt-4 max-w-xl text-lg leading-8 text-slate-400">{description}</p>
    </section>
  );
}
