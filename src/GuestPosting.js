'use strict'
;(() => {
  const copy = {
    open: ['公開課題を起票', 'New public issue'],
    publicAi: ['安全検査を通った公開課題の種別・件名・本文は、このプロジェクトが許可した外部AIに送信される場合があります。',
      'The type, title and description of public issues that pass safety checks may be shared with external AI authorized by this project.'],
    triage: ['安全検査に通った件名・本文・種別とタグ候補は、初回のタグ付けのために Codex へ1回送信します。',
      'After safety checks, the title, description, type and tag options are sent to Codex once for initial tagging.'],
    translation: ['初めて公開する課題は、安全検査を通った件名と本文を英訳のため Codex に1回送信し、検査を通った訳文を自動公開します。',
      'For newly public issues, the title and description are sent to Codex once after safety checks. English translations that pass checks are published automatically.'],
    close: ['閉じる', 'Close'],
    destination: ['公開先', 'Publish to'],
    rules: ['投稿内容は全世界に即時公開されます。個人情報や機密情報を含めないでください。URLや画像は投稿できません。',
      'Anyone can see your issue as soon as you publish it. Leave out personal or confidential information. URLs and images are not allowed.'],
    access: ['投稿にはパスキーが必要です。投稿者名は匿名名が自動で割り当てられます。',
      'Use a passkey to post. You’ll be assigned an anonymous posting name.'],
    register: ['パスキーを新規作成', 'Create a passkey'],
    login: ['パスキーでログイン', 'Sign in with a passkey'],
    logout: ['ログアウト', 'Sign out'],
    name: ['投稿者名', 'Posting name'],
    retry: ['投稿状況を再確認', 'Check posting status again'],
    title: ['件名', 'Title'],
    titleHint: ['必須・1〜160文字', 'Required · 1–160 characters'],
    body: ['本文', 'Description'],
    bodyHint: ['必須・1〜4,000文字', 'Required · 1–4,000 characters'],
    review: ['公開前に確認', 'Review before publishing'],
    reviewTitle: ['公開内容の確認', 'Confirm public issue'],
    reviewText: ['件名と本文を確認してください。「公開する」を押すと、このプロジェクトで全世界に即時公開されます。',
      'Check the title and description. Selecting Publish immediately makes this issue visible to anyone in this project’s public workspace.'],
    edit: ['入力に戻る', 'Back to editing'],
    publish: ['公開する', 'Publish'],
    checking: ['投稿状況を確認中…', 'Checking posting status…'],
    authenticating: ['パスキーを確認中…', 'Waiting for your passkey…'],
    signingOut: ['ログアウト中…', 'Signing out…'],
    publishing: ['公開処理中…', 'Publishing…'],
    invalidTitle: ['件名を1〜160文字で入力してください。', 'Enter a title of 1–160 characters.'],
    invalidBody: ['本文を1〜4,000文字で入力してください。', 'Enter a description of 1–4,000 characters.'],
    invalidSubmission: ['入力内容を確認してください。件名と本文は必須です。URLや画像は投稿できません。',
      'Check your submission. The title and description are required. URLs and images are not allowed.'],
    invalidRequest: ['操作を受け付けられませんでした。もう一度お試しください。', 'That request could not be accepted. Try again.'],
    expired: ['パスキーでログインし直してください。入力内容は保持されています。',
      'Sign in again with your passkey. Your draft is still here.'],
    blocked: ['現在、このプロジェクトには投稿できません。', 'You can’t post to this project right now.'],
    revised: ['公開先の設定が更新されました。公開前に内容をもう一度確認してください。',
      'The project’s public posting settings changed. Review your issue again before publishing.'],
    limited: ['操作が続いているため制限されています。少し待ってからお試しください。', 'Too many requests. Wait a moment and try again.'],
    unavailable: ['このプロジェクトの公開投稿は停止中です。', 'Public posting is currently unavailable for this project.'],
    statusError: ['投稿状況を確認できませんでした。再確認してください。', 'Couldn’t check posting status. Try checking again.'],
    requestError: ['操作を完了できませんでした。もう一度お試しください。', 'Couldn’t finish that request. Try again.'],
    publishError: ['公開結果を確認できませんでした。入力内容を保持しています。もう一度お試しください。',
      'Couldn’t confirm publication. Your draft is still here. Try again.'],
    unsupported: ['このブラウザーではパスキーを利用できません。対応ブラウザーで開いてください。',
      'This browser doesn’t support passkeys here. Open this page in a browser that supports passkeys.'],
    passkeyCancelled: ['パスキーの操作を完了できませんでした。もう一度お試しください。',
      'The passkey prompt didn’t complete. Try again.'],
    passkeyExists: ['この端末にパスキーがある場合は、パスキーでログインしてください。',
      'If this device already has a passkey, sign in with it.']
  }
  const message = key => key ? copy[key][document.documentElement.lang === 'ja' ? 0 : 1] : ''
  const labels = new WeakMap()
  let current

  function node(tag, id, label) {
    const element = document.createElement(tag)
    if (id) element.id = 'guestPosting' + id
    if (label) labels.set(element, label)
    return element
  }

  function button(id, label, primary = false) {
    const element = node('button', id, label)
    element.type = 'button'
    if (primary) element.className = 'guestPostingPrimary'
    return element
  }

  function actions(...buttons) {
    const element = node('div')
    element.className = 'guestPostingActions'
    element.append(...buttons)
    return element
  }

  function namedLine(label) {
    const element = node('p')
    const value = node('bdi')
    element.append(node('strong', '', label), ' · ', value)
    return [element, value]
  }

  function field(tag, id, label, hint, maxLength) {
    const wrapper = node('div')
    wrapper.className = 'guestPostingField'
    const caption = node('label', '', label)
    const input = node(tag, id)
    const help = node('small', id + 'Hint', hint)
    caption.htmlFor = input.id
    input.setAttribute('aria-describedby', help.id)
    input.required = true
    input.maxLength = maxLength
    input.dir = 'auto'
    wrapper.append(caption, help, input)
    return input
  }

  class RequestError extends Error {
    constructor(status) {
      super('Public posting request failed')
      this.status = status
    }
  }

  async function request(scope, action, body = {}) {
    const response = await fetch(`/public-actions/${scope.slug}/${action}`, {
      method: 'POST', mode: 'same-origin', credentials: 'same-origin', redirect: 'error', cache: 'no-store',
      headers: { 'Content-Type': 'application/json', 'X-Demiglace-Public': '1' },
      body: JSON.stringify(body), signal: AbortSignal.any([scope.signal, AbortSignal.timeout(15000)])
    })
    if (!response.ok) throw new RequestError(response.status)
    return response.json()
  }

  function mount(slug) {
    const controller = new AbortController()
    const scope = { slug, signal: controller.signal }
    let session, pending, error, attempt
    let reviewing = false
    const host = node('div')
    host.id = 'guestPosting'
    const open = button('Open', 'open', true)
    const panel = node('section', 'Panel')
    panel.className = 'guestPanel'
    panel.hidden = true
    open.setAttribute('aria-controls', panel.id)
    open.setAttribute('aria-expanded', 'false')
    const heading = node('h2', 'Heading', 'open')
    heading.tabIndex = -1
    panel.setAttribute('aria-labelledby', heading.id)
    const close = button('Close', 'close')
    const header = actions(heading, close)
    header.classList.add('guestPostingHeader')
    const [destination, project] = namedLine('destination')
    const rules = node('p', 'Rules', 'rules')
    const publicAi = node('p', 'PublicAi', 'publicAi')
    const triage = node('p', 'Triage', 'triage')
    const translation = node('p', 'Translation', 'translation')
    const activity = node('p', 'Status')
    activity.setAttribute('role', 'status')
    const alert = node('p', 'Error')
    alert.setAttribute('role', 'alert')
    alert.tabIndex = -1
    const retry = button('Retry', 'retry')
    const auth = node('div', 'Auth')
    const register = button('Register', 'register')
    const login = button('Login', 'login', true)
    auth.append(node('p', '', 'access'), actions(login, register))
    const account = node('div', 'Account')
    const [identity, name] = namedLine('name')
    const logout = button('Logout', 'logout')
    account.append(actions(identity, logout))
    const form = node('form', 'Form')
    form.noValidate = true
    const title = field('input', 'Title', 'title', 'titleHint', 160)
    const body = field('textarea', 'Body', 'body', 'bodyHint', 4000)
    body.rows = 7
    const review = button('Review', 'review', true)
    review.type = 'submit'
    const confirmation = node('div', 'Confirmation')
    const confirmHeading = node('h3', 'ConfirmHeading', 'reviewTitle')
    confirmHeading.tabIndex = -1
    const edit = button('Edit', 'edit')
    const publish = button('Publish', 'publish', true)
    confirmation.append(confirmHeading, node('p', '', 'reviewText'), actions(edit, publish))
    form.append(title.parentElement, body.parentElement, review, confirmation)
    panel.append(header, destination, rules, publicAi, triage, translation, activity, alert, retry, auth, account, form)
    host.append(open, panel)
    document.getElementById('guestStatus').after(host)
    const localized = [...host.querySelectorAll('*')].filter(element => labels.has(element))
    let language

    function render() {
      if (language !== document.documentElement.lang) {
        language = document.documentElement.lang
        for (const element of localized) element.textContent = message(labels.get(element))
      }
      project.textContent = scope.project
      name.textContent = session?.name ?? ''
      auth.hidden = !session || session.signedIn || session.blocked
      account.hidden = !session?.signedIn
      form.hidden = !session?.signedIn || session.blocked
      publicAi.hidden = form.hidden || !session?.publicAi
      triage.hidden = form.hidden || !session?.automaticTriage
      translation.hidden = form.hidden || !session?.automaticTranslation
      retry.hidden = !!session || (pending === 'checking' && document.activeElement !== retry)
      review.hidden = reviewing
      confirmation.hidden = !reviewing
      title.readOnly = body.readOnly = reviewing
      for (const element of [retry, register, login, logout, review, edit, publish]) {
        if (pending) element.setAttribute('aria-disabled', 'true')
        else element.removeAttribute('aria-disabled')
      }
      const statusText = message(pending)
      if (activity.textContent !== statusText) activity.textContent = statusText
      const errorText = message(error || (session?.blocked ? 'blocked' : ''))
      if (alert.textContent !== errorText) alert.textContent = errorText
    }

    async function checkStatus() {
      session = await request(scope, 'status')
    }

    async function run(progress, work) {
      if (pending || scope.signal.aborted) return
      const focused = document.activeElement
      error = ''
      pending = progress
      render()
      try {
        await work()
      } catch (failure) {
        if (scope.signal.aborted) return
        switch (failure.status) {
          case 400:
          case 422:
            if (progress === 'publishing') reviewing = false
            error = progress === 'publishing' ? 'invalidSubmission' : 'invalidRequest'
            break
          case 401:
            session = { signedIn: false, blocked: false }
            reviewing = false
            error = 'expired'
            break
          case 403:
          case 404:
            session = undefined
            reviewing = false
            error = failure.status === 403 ? 'blocked' : 'unavailable'
            break
          case 409:
            if (progress !== 'publishing') {
              error = 'invalidRequest'
              break
            }
            reviewing = false
            session = undefined
            pending = 'checking'
            render()
            await checkStatus().then(() => { error = session.blocked ? 'blocked' : 'revised' }, statusFailure => {
              error = statusFailure.status === 404 ? 'unavailable' : statusFailure.status === 403 ? 'blocked' :
                statusFailure.status === 429 ? 'limited' : 'statusError'
            })
            break
          case 429:
            error = 'limited'
            break
          default:
            error = failure.messageKey || (progress === 'publishing' ? 'publishError' :
              progress === 'checking' ? 'statusError' : 'requestError')
        }
      } finally {
        if (!scope.signal.aborted) {
          pending = undefined
          render()
          if (!panel.hidden && panel.contains(focused) &&
              (document.activeElement === document.body || document.activeElement === focused)) {
            if (progress === 'publishing' && error && !form.hidden) alert.focus()
            else if (focused.closest('[hidden]')) {
              const next = !form.hidden ? title : !auth.hidden ? login : !retry.hidden ? retry : heading
              next.focus()
            }
          }
        }
      }
    }

    function expand(expanded) {
      panel.hidden = !expanded
      open.setAttribute('aria-expanded', String(expanded))
      if (!expanded) {
        open.focus()
        return
      }
      heading.focus()
      if (!session && !error) run('checking', checkStatus)
    }

    async function authenticate(action) {
      const creating = action === 'register'
      const methods = window.PublicKeyCredential
      const parse = creating ? methods?.parseCreationOptionsFromJSON : methods?.parseRequestOptionsFromJSON
      if (!window.isSecureContext || !navigator.credentials || !parse || typeof methods.prototype.toJSON !== 'function') {
        error = 'unsupported'
        return
      }
      const { challengeId, options } = await request(scope, action + '-options')
      const publicKey = parse.call(methods, options)
      const operation = creating ? 'create' : 'get'
      let credential
      try {
        credential = await navigator.credentials[operation]({ publicKey, signal: scope.signal })
      } catch (failure) {
        const messageKey = failure.name === 'InvalidStateError' && creating ? 'passkeyExists' : 'passkeyCancelled'
        throw Object.assign(new Error('Passkey operation failed'), { messageKey })
      }
      if (!credential) {
        error = 'passkeyCancelled'
        return
      }
      session = await request(scope, action, { challengeId, credential: credential.toJSON() })
    }

    function readDraft() {
      return { title: title.value.trim(), body: body.value.trim() }
    }

    open.onclick = () => expand(panel.hidden)
    close.onclick = () => expand(false)
    panel.addEventListener('keydown', event => {
      if (event.key !== 'Escape' || event.defaultPrevented || event.isComposing) return
      event.preventDefault()
      event.stopPropagation()
      expand(false)
    })
    retry.onclick = () => run('checking', checkStatus)
    register.onclick = () => run('authenticating', () => authenticate('register'))
    login.onclick = () => run('authenticating', () => authenticate('login'))
    logout.onclick = () => run('signingOut', async () => {
      session = await request(scope, 'logout')
      reviewing = false
    })
    for (const input of [title, body]) input.oninput = () => input.removeAttribute('aria-invalid')
    form.onsubmit = event => {
      event.preventDefault()
      if (pending || form.hidden || reviewing) return
      const draft = readDraft()
      for (const [input, value, invalid] of [[title, draft.title, 'invalidTitle'], [body, draft.body, 'invalidBody']]) {
        if (value && value.length <= input.maxLength) continue
        input.setAttribute('aria-invalid', 'true')
        error = invalid
        render()
        input.focus()
        return
      }
      error = ''
      reviewing = true
      render()
      confirmHeading.focus()
    }
    edit.onclick = () => {
      if (pending) return
      reviewing = false
      error = ''
      render()
      title.focus()
    }
    publish.onclick = async () => {
      if (form.hidden || !reviewing) return
      let number
      await run('publishing', async () => {
        const draft = readDraft()
        if (attempt?.title !== draft.title || attempt?.body !== draft.body)
          attempt = { ...draft, requestId: crypto.randomUUID() }
        const result = await request(scope, 'create', { ...attempt, revision: session.revision, name: session.name,
          ...(session.publicAi ? { publicAiNotice: true } : {}),
          ...(session.automaticTriage ? { triageNotice: true } : {}),
          ...(session.automaticTranslation ? { translationNotice: true } : {}) })
        if (!Number.isSafeInteger(result.number) || result.number < 1) throw new Error('Invalid public issue number')
        number = result.number
      })
      if (!number || scope.signal.aborted) return
      form.reset()
      reviewing = false
      attempt = undefined
      expand(false)
      render()
      location.hash = '#/issues/' + number
      await window.refreshGuest?.()
    }
    scope.update = projectName => {
      scope.project = projectName
      render()
    }
    scope.dispose = () => {
      controller.abort()
      host.remove()
    }
    return scope
  }

  window.guestPosting = projectNameOrNull => {
    const path = /^\/public\/([a-z][a-z0-9-]{0,39})$/.exec(location.pathname)
    const slug = typeof projectNameOrNull === 'string' && window === window.top && /^https?:$/.test(location.protocol)
      ? path?.[1] : undefined
    if (current && current.slug !== slug) {
      current.dispose()
      current = undefined
    }
    if (!slug) return
    current ??= mount(slug)
    current.update(projectNameOrNull)
  }
})()
