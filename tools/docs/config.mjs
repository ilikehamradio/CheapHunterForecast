// What tools/docs/build.mjs needs to know about this repo (the rest of tools/docs/ is the same in both projects).
export default {
  name: 'CheapHunter Forecast',
  repo: 'ilikehamradio/CheapHunterForecast',
  branch: 'master',
  /** The docs website (GitHub Pages, .github/workflows/pages.yml). */
  siteUrl: 'https://ilikehamradio.github.io/CheapHunterForecast/',
  /** The user guide on GitHub: the fallback when the website can't be reached. */
  guideUrl: 'https://github.com/ilikehamradio/CheapHunterForecast/blob/master/docs/user-guide.md',
  /** The search code, also copied into the website. */
  searchModule: 'src/chforecast/webapp/howto-search.js',
  /** The How-to bundle the server's web app serves (works without internet): its data, and copies of its pictures. */
  bundle: { json: 'src/chforecast/webapp/howto.json', images: 'src/chforecast/webapp/howto', width: 800, quality: 60 },
  site: {
    exclude: ['docs/GAMEPLAN.md'],
    nav: [['install/start.html', 'Install']],
    lead: 'Type what you want to do, and the matching how-to opens with its steps and a picture of the screen.',
    example: 'share with a buddy, camera direction, photos not showing',
    footer:
      'CheapHunter Forecast is free, open-source software (GPL-3.0-or-later), provided as-is with no warranty. The forecast is a guide, not a promise, and not legal advice: always check your state’s regulations. Screenshots use made-up demo data; the demo trail-camera photos are by the project author, under CC BY 4.0 (see media.html).',
  },
};
