module.exports = {
  ci: {
    collect: {
      url: ['http://127.0.0.1:4200/'],
      numberOfRuns: 3,
      startServerCommand:
        'npm start -- --host 127.0.0.1 --port 4200 --configuration production',
      startServerReadyTimeout: 120000,
      settings: {
        chromeFlags: '--headless=new',
      },
    },
    assert: {
      assertions: {
        'categories:performance': ['warn', { minScore: 0 }],
        'categories:accessibility': ['warn', { minScore: 0 }],
        'categories:best-practices': ['warn', { minScore: 0 }],
        'categories:seo': ['warn', { minScore: 0 }],
      },
    },
    upload: {
      target: 'filesystem',
    },
  },
};
