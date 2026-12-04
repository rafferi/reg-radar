export default function BackgroundBlobs() {
  return (
    <div
      className="fixed inset-0 overflow-hidden pointer-events-none"
      style={{ zIndex: -1 }}
      aria-hidden="true"
    >
      {/* Фиолетовый — верх/лево */}
      <div
        className="absolute rounded-full blur-3xl"
        style={{
          top: '-12%',
          left: '-8%',
          width: '520px',
          height: '520px',
          background: 'radial-gradient(circle, rgba(124, 92, 252, 0.55) 0%, transparent 70%)',
          opacity: 0.6,
          animation: 'floatBlob 22s ease-in-out infinite alternate',
        }}
      />

      {/* Зелёный — низ/право, самый большой */}
      <div
        className="absolute rounded-full blur-3xl"
        style={{
          bottom: '0%',
          right: '-10%',
          width: '600px',
          height: '600px',
          background: 'radial-gradient(circle, rgba(16, 185, 129, 0.45) 0%, transparent 70%)',
          opacity: 0.55,
          animation: 'floatBlob 25s ease-in-out infinite alternate-reverse',
        }}
      />

      {/* Оранжевый — центр */}
      <div
        className="absolute rounded-full blur-3xl"
        style={{
          top: '38%',
          left: '34%',
          width: '420px',
          height: '420px',
          background: 'radial-gradient(circle, rgba(245, 158, 11, 0.4) 0%, transparent 70%)',
          opacity: 0.5,
          animation: 'floatBlob 18s ease-in-out infinite alternate',
        }}
      />

      {/* Тёплый — правый нижний угол (новый) */}
      <div
        className="absolute rounded-full blur-3xl"
        style={{
          bottom: '-8%',
          right: '12%',
          width: '360px',
          height: '360px',
          background: 'radial-gradient(circle, rgba(245, 158, 11, 0.35) 0%, transparent 70%)',
          opacity: 0.55,
          animation: 'floatBlob 20s ease-in-out infinite alternate-reverse',
        }}
      />
    </div>
  );
}