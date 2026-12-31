const siteName = '见习魔女KOKOME'

export function setPageTitle(page) {
  document.title = page ? page + ' · ' + siteName : siteName
}
