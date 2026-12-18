type PlaceholderPageProps = {
  title: string;
  description: string;
};

export function PlaceholderPage({ title, description }: PlaceholderPageProps) {
  return (
    <section aria-labelledby="placeholder-title" className="page-shell">
      <p className="page-eyebrow">Coming soon</p>
      <h1 className="page-title" id="placeholder-title">{title}</h1>
      <p className="page-description">{description}</p>
    </section>
  );
}
