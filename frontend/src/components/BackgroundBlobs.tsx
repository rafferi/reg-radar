export default function BackgroundBlobs() {
  return (
    <div
      className="fixed inset-0 overflow-hidden pointer-events-none"
      style={{ zIndex: -1 }}
      aria-hidden="true"
    >
      {/* Фиолетовый — крупный, верх/лево */}
      <div
        className="absolute rounded-full blur-3xl"
        style={{
          top: '-15%',
          left: '-10%',
          width: '620px',
          height: '620px',
          background: 'radial-gradient(circle, rgba(124, 92, 252, 0.5) 0%, transparent 70%)',
          opacity: 0.7,
          animation: 'floatBlob 22s ease-in-out infinite alternate',
        }}
      />

      {/* Зелёный — низ/право */}
      <div
        className="absolute rounded-full blur-3xl"
        style={{
          bottom: '-5%',
          right: '-12%',
          width: '550px',
          height: '550px',
          background: 'radial-gradient(circle, rgba(16, 185, 129, 0.45) 0%, transparent 70%)',
          opacity: 0.6,
          animation: 'floatBlob 25s ease-in-out infinite alternate-reverse',
        }}
      />

      {/* Оранжевый — центр */}
      <div
        className="absolute rounded-full blur-3xl"
        style={{
          top: '35%',
          left: '32%',
          width: '440px',
          height: '440px',
          background: 'radial-gradient(circle, rgba(245, 158, 11, 0.4) 0%, transparent 70%)',
          opacity: 0.55,
          animation: 'floatBlob 20s ease-in-out infinite alternate',
        }}
      />

      {/* Тёплый — правый нижний, чуть выше розового */}
      <div
        className="absolute rounded-full blur-3xl"
        style={{
          bottom: '12%',
          right: '8%',
          width: '380px',
          height: '380px',
          background: 'radial-gradient(circle, rgba(245, 158, 11, 0.35) 0%, transparent 70%)',
          opacity: 0.6,
          animation: 'floatBlob 23s ease-in-out infinite alternate-reverse',
        }}
      />

      {/* Розовый/коралловый — самый правый нижний угол */}
      <div
        className="absolute rounded-full blur-3xl"
        style={{
          bottom: '-10%',
          right: '18%',
          width: '500px',
          height: '500px',
          background: 'radial-gradient(circle, rgba(236, 72, 153, 0.4) 0%, transparent 70%)',
          opacity: 0.65,
          animation: 'floatBlob 21s ease-in-out infinite alternate',
        }}
      />
    </div>
  );
}