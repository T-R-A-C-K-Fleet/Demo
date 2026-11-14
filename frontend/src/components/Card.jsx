export default function Card({ step, title, children, className = "" }) {
  return (
    <section className={"card " + className}>
      {title && (
        <header className="card-head">
          {step && <span className="step">{step}</span>}
          <h2>{title}</h2>
        </header>
      )}
      {children}
    </section>
  );
}
