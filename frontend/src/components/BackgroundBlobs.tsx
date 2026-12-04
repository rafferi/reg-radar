export default function BackgroundBlobs() {
  return (
    <div
      className="fixed inset-0 overflow-hidden pointer-events-none"
      style={{ zIndex: -1 }}
      aria-hidden="true"
    >
      <div
        className="absolute rounded-full blur-3xl"
        style={{
          top: '-10%',
          left: '-5%',
          width: '500px',
          height: '500px',
          background: 'radial-gradient(circle, rgba(124, 92, 252, 0.4) 0%, transparent 70%)',
          opacity: 0.5,
          animation: 'floatBlob 22s ease-in-out infinite alternate',
        }}
      />
      <div
        className="absolute rounded-full blur-3xl"
        style={{
          bottom: '5%',
          right: '-8%',
          width: '600px',
          height: '600px',
          background: 'radial-gradient(circle, rgba(16, 185, 129, 0.35) 0%, transparent 70%)',
          opacity: 0.4,
          animation: 'floatBlob 25s ease-in-out infinite alternate-reverse',
        }}
      />
      <div
        className="absolute rounded-full blur-3xl"
        style={{
          top: '40%',
          left: '35%',
          width: '400px',
          height: '400px',
          background: 'radial-gradient(circle, rgba(245, 158, 11, 0.3) 0%, transparent 70%)',
          opacity: 0.35,
          animation: 'floatBlob 18s ease-in-out infinite alternate',
        }}
      />
    </div>
  );
}