(function () {
  "use strict";

  const source = document.getElementById("chart-data");
  if (!source || typeof Chart === "undefined") {
    return;
  }
  const data = JSON.parse(source.textContent);
  if (!data.labels.length) {
    return;
  }

  const money = new Intl.NumberFormat("ru-RU", {
    style: "currency",
    currency: data.currency,
    maximumFractionDigits: 2,
  });
  const formatValue = (value) => money.format(value);

  const categoryCanvas = document.getElementById("categoryChart");
  if (categoryCanvas) {
    new Chart(categoryCanvas, {
      type: "doughnut",
      data: {
        labels: data.labels,
        datasets: [{ data: data.before, backgroundColor: data.colors, borderWidth: 1 }],
      },
      options: {
        maintainAspectRatio: false,
        plugins: {
          legend: { position: "bottom" },
          tooltip: {
            callbacks: {
              label: (ctx) => {
                const total = ctx.dataset.data.reduce((sum, value) => sum + value, 0);
                const share = total ? ((ctx.parsed / total) * 100).toFixed(1) : 0;
                return `${ctx.label}: ${formatValue(ctx.parsed)} (${share}%)`;
              },
            },
          },
        },
      },
    });
  }

  const compareCanvas = document.getElementById("compareChart");
  if (compareCanvas) {
    new Chart(compareCanvas, {
      type: "bar",
      data: {
        labels: data.labels,
        datasets: [
          { label: "Сейчас", data: data.before, backgroundColor: "rgba(220, 53, 69, 0.75)" },
          { label: "После оптимизации", data: data.after, backgroundColor: "rgba(25, 135, 84, 0.75)" },
        ],
      },
      options: {
        maintainAspectRatio: false,
        scales: { y: { beginAtZero: true, ticks: { callback: formatValue } } },
        plugins: {
          legend: { position: "bottom" },
          tooltip: { callbacks: { label: (ctx) => `${ctx.dataset.label}: ${formatValue(ctx.parsed.y)}` } },
        },
      },
    });
  }
})();
