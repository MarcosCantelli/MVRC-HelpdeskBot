// Esteira do MVRC-HelpdeskBot, no modelo do Crochê da Juka, com os blocos da
// jenkins-shared-library.
//
// Toda branch: testes, Trivy (código e imagens), SonarQube + quality gate,
// imagens ARM v7 e OWASP ZAP contra a API do próprio build.
// Só a main: push para o GHCR, deploy direto no Raspberry Pi (o único
// ambiente, sem aprovação manual) e release X.Y.Z no GitHub (a mesma tag das
// imagens).
//
// Credenciais no Jenkins: ghcr-credentials, github-pat, telegram-token-id,
// telegram-admin-id, supabase-db-url.
//
// Uma vez, antes do primeiro deploy:
//   sudo -u jenkins ssh-keyscan -H 192.168.31.229 >> /var/lib/jenkins/.ssh/known_hosts
//   (no Raspberry) sudo install -d -o mvrc -g mvrc -m 750 /opt/helpdeskbot
@Library('shared-lib@DEV') _

@groovy.transform.Field
List IMAGENS = ['ghcr.io/marcoscantelli/helpdesk-api', 'ghcr.io/marcoscantelli/helpdesk-bot']

@groovy.transform.Field
String GITHUB_REPO = 'MarcosCantelli/MVRC-HelpdeskBot'

def bindingsDoDeploy() {
    return [
        string(credentialsId: 'telegram-token-id', variable: 'TELEGRAM_TOKEN'),
        string(credentialsId: 'telegram-admin-id', variable: 'TELEGRAM_CHAT_ID'),
        string(credentialsId: 'supabase-db-url', variable: 'DATABASE_URL')
    ]
}

pipeline {
    agent any

    triggers {
        githubPush()
        pollSCM('H/2 * * * *')
    }

    options {
        timestamps()
        disableConcurrentBuilds()
        // Compilar para ARM sob emulação é lento.
        timeout(time: 60, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '15', daysToKeepStr: '15'))
    }

    environment {
        RASPBERRY_HOST = '192.168.31.229'
        IMAGE_TAG = pipelineUtils.imageTag(env.BRANCH_NAME, env.BUILD_NUMBER)
    }

    stages {

        stage('Checkout') {
            steps {
                script {
                    def scmVars = checkout scm
                    // Job multibranch define BRANCH_NAME; job simples, só GIT_BRANCH.
                    env.BRANCH = env.BRANCH_NAME ?: (scmVars.GIT_BRANCH ?: '').replaceFirst(/^origin\//, '')
                    env.COMMIT = scmVars.GIT_COMMIT
                    pipelineUtils.logCheckout()
                    pipelineUtils.checkAgentDisk()
                }
            }
        }

        stage('Conferir credenciais do deploy') {
            when { expression { env.BRANCH == 'main' } }
            steps {
                script { pipelineUtils.checkCredentials(bindingsDoDeploy(), 'deploy no Raspberry') }
            }
        }

        stage('Testes unitários') {
            steps {
                script {
                    devopsPipeline.runTestCommand(
                        path: '.',
                        install: 'python3 -m venv venv && . venv/bin/activate && pip install -q --upgrade pip && pip install -q -r requirements-dev.txt',
                        command: '. venv/bin/activate && TEST_ENV=true python -m pytest --cov=app --cov-report=xml:coverage.xml --junitxml=junit.xml',
                        junit: 'junit.xml',
                        timeoutMinutes: 12)
                }
            }
        }

        stage('Trivy: código') {
            steps {
                script {
                    env.PROJECT_PATH = '.'
                    devopsPipeline.trivyScan()
                }
            }
        }

        // devopsPipeline.sonarAnalysis() usa sonar.sources=., que conflita com a
        // pasta tests/ deste projeto: o scanner roda aqui e o gate é o da lib.
        stage('SonarQube') {
            steps {
                script {
                    env.PROJECT_PATH = '.'
                    withSonarQubeEnv('SonarQube') {
                        sh '''
                            set -e
                            mkdir -p .scannerwork && chmod 777 .scannerwork
                            docker run --rm \
                              -e SONAR_HOST_URL="$SONAR_HOST_URL" \
                              -e SONAR_TOKEN="$SONAR_AUTH_TOKEN" \
                              -v "$(pwd):$(pwd)" \
                              -w "$(pwd)" \
                              sonarsource/sonar-scanner-cli \
                              -Dsonar.working.directory="$(pwd)/.scannerwork"
                        '''
                    }
                    devopsPipeline.qualityGate()
                }
            }
        }

        stage('Build das imagens (ARM v7)') {
            steps {
                sh 'docker run --privileged --rm tonistiigi/binfmt --install arm'
                script {
                    // O Raspberry é ARM v7; o builder "default" deixa a imagem
                    // no Docker local, para o Trivy e o ZAP antes do push.
                    withEnv(['DOCKER_DEFAULT_PLATFORM=linux/arm/v7', 'DOCKER_BUILDKIT=1', 'BUILDX_BUILDER=default']) {
                        dockerImage.build(image: IMAGENS[0], tag: env.IMAGE_TAG, context: '.',
                            dockerfile: 'Dockerfile.api', cacheBustArg: 'APT_UPGRADE_EM')
                        dockerImage.build(image: IMAGENS[1], tag: env.IMAGE_TAG, context: '.',
                            dockerfile: 'Dockerfile.bot', cacheBustArg: 'APT_UPGRADE_EM')
                    }
                }
            }
        }

        stage('Trivy: imagens') {
            steps {
                script {
                    dockerImage.scan(images: [IMAGENS[0] + ':' + env.IMAGE_TAG, IMAGENS[1] + ':' + env.IMAGE_TAG])
                }
            }
        }

        // DAST contra um container descartável do próprio build, com SQLite:
        // roda antes do deploy e não toca no banco nem no Raspberry.
        stage('OWASP ZAP: DAST') {
            steps {
                script {
                    env.ZAP_ALVO = "helpdesk-zap-${env.BUILD_NUMBER}"
                    env.ZAP_IMAGEM = IMAGENS[0] + ':' + env.IMAGE_TAG
                    try {
                        sh 'docker run -d --name "$ZAP_ALVO" --platform linux/arm/v7 -e DATABASE_URL=sqlite:////tmp/zap.db "$ZAP_IMAGEM"'
                        String ip = sh(returnStdout: true,
                            script: 'docker inspect -f "{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}" "$ZAP_ALVO"').trim()
                        pipelineUtils.waitForHttp(url: "http://${ip}:5000/health", label: 'API de teste', attempts: 36)
                        devopsPipeline.owaspZapScan("http://${ip}:5000/health")
                    } finally {
                        sh 'docker rm -f "$ZAP_ALVO" > /dev/null 2>&1 || true'
                    }
                }
            }
        }

        stage('Número da versão (release)') {
            when { expression { env.BRANCH == 'main' } }
            steps {
                catchError(buildResult: 'UNSTABLE', stageResult: 'FAILURE') {
                    script { env.VERSAO_RELEASE = githubRelease.next(repo: GITHUB_REPO) }
                    echo "Versão desta release: ${env.VERSAO_RELEASE}"
                }
            }
        }

        stage('Push para GHCR') {
            when { expression { env.BRANCH == 'main' } }
            steps {
                script { dockerImage.push(images: IMAGENS, tag: env.IMAGE_TAG, extraTags: [env.VERSAO_RELEASE]) }
            }
        }

        stage('Deploy no Raspberry Pi') {
            when { expression { env.BRANCH == 'main' } }
            steps {
                script {
                    composeDeploy.deploy(
                        // A lib exige um rótulo de ambiente; aqui só existe o Raspberry.
                        targetEnv: 'RASPBERRY',
                        host: env.RASPBERRY_HOST,
                        appDir: '/opt/helpdeskbot',
                        composeFile: 'docker-compose.yml',
                        credentials: bindingsDoDeploy(),
                        envFile: [TELEGRAM_TOKEN: null, TELEGRAM_CHAT_ID: null, DATABASE_URL: null],
                        // O banco é uma DATABASE_URL só; o teste da lib espera DB_*.
                        dbCheck: false,
                        stopBeforeDbCheck: false,
                        mainService: 'api',
                        tailServices: ['bot'],
                        healthUrls: ['http://127.0.0.1:5000/health'])
                }
            }
        }

        // Só chega aqui se o deploy terminou saudável.
        stage('Release no GitHub') {
            when { expression { env.BRANCH == 'main' } }
            steps {
                script {
                    if (!env.VERSAO_RELEASE) {
                        unstable('Sem número de versão: crie a release no GitHub à mão.')
                    } else {
                        catchError(buildResult: 'UNSTABLE', stageResult: 'FAILURE') {
                            githubRelease.create(repo: GITHUB_REPO, version: env.VERSAO_RELEASE, commit: env.COMMIT,
                                body: 'Imagens no GHCR: helpdesk-api:{versao} e helpdesk-bot:{versao}.\n\n')
                        }
                    }
                }
            }
        }
    }

    post {
        always {
            // Só as imagens deste build: nada de "system prune" num Jenkins compartilhado.
            script { dockerImage.cleanup(images: IMAGENS, tags: [env.IMAGE_TAG, env.VERSAO_RELEASE]) }
            cleanWs()
        }
    }
}
