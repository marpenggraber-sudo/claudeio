App({
  globalData: {
    // MS_Melodio 后端网关地址
    apiBase: 'http://localhost:8080/api/user',  // 用户服务 API
    musicApiBase: 'http://localhost:8080/api/music',  // 音乐服务 API
    isLoggedIn: false,
    nickname: '',
    userId: null,
    userNickname: null
  }
})
