#include "enhanced.h"
#include "session.h"
#include <errno.h>
#include <fcntl.h>
#include <string.h>
#include <strings.h>
#include <unistd.h>
#ifdef __APPLE__
#include <CommonCrypto/CommonKeyDerivation.h>
#include <CommonCrypto/CommonCryptor.h>
#else
#include <openssl/evp.h>
#endif

/* MCMS v5 account records use PBKDF2-HMAC-SHA256 with an independent salt. */
#define ACCOUNT_ITERATIONS 600000

static int derive(const char *password, const uint8_t salt[16], uint8_t digest[32])
{
#ifdef __APPLE__
    return CCKeyDerivationPBKDF(kCCPBKDF2,password,strlen(password),salt,16,
                                kCCPRFHmacAlgSHA256,ACCOUNT_ITERATIONS,digest,32)==kCCSuccess;
#else
    return PKCS5_PBKDF2_HMAC(password,(int)strlen(password),salt,16,ACCOUNT_ITERATIONS,
                             EVP_sha256(),32,digest)==1;
#endif
}

static int fill_salt(uint8_t salt[16])
{
    int fd=open("/dev/urandom",O_RDONLY);
    if (fd<0) return 0;
    size_t at=0;
    while (at<16) {
        ssize_t n=read(fd,salt+at,16-at);
        if (n<0 && errno==EINTR) continue;
        if (n<=0) break;
        at+=(size_t)n;
    }
    return close(fd)==0 && at==16;
}

int account_name_valid(const char name[16])
{
    size_t n=strnlen(name,16);
    if (!n || n==16) return 0;
    for (size_t i=0;i<n;i++) {
        char c=name[i];
        if (!((c>='a' && c<='z') || (c>='A' && c<='Z') ||
              (c>='0' && c<='9') || c=='_' || c=='-')) return 0;
    }
    for (size_t i=n+1;i<16;i++) if (name[i]) return 0;
    return 1;
}

int account_exists(const market_store *s, uint32_t id)
{
    return session_user_exists(id) || (id>=MCM_FIRST_LOCAL_USER &&
           (size_t)(id-MCM_FIRST_LOCAL_USER)<s->enhanced.account_count);
}

static size_t find_account(const mcm_enhanced *e, const char *name)
{
    for (size_t i=0;i<e->account_count;i++)
        if (!strcasecmp(e->accounts[i].username,name)) return i;
    return e->account_count;
}

static uint16_t create_account(market_store *s, const char name[16], const char *password, uint32_t *id)
{
    mcm_enhanced *e=&s->enhanced;
    if (!account_name_valid(name) || (password && strlen(password)<8))
        return MCM_STATUS_INVALID_MESSAGE;
    if (session_name_reserved(name) || find_account(e,name)<e->account_count)
        return MCM_STATUS_CONFLICT;
    if (e->account_count==MCM_LOCAL_ACCOUNTS) return MCM_STATUS_RESOURCE_LIMIT;
    mcm_local_account account={0};
    memcpy(account.username,name,sizeof account.username);
    /* v5 stores an all-zero salt and verifier for a passwordless campus identity. */
    if (password && (!fill_salt(account.salt) || !derive(password,account.salt,account.verifier)))
        return MCM_STATUS_INTERNAL_ERROR;
    *id=MCM_FIRST_LOCAL_USER+(uint32_t)e->account_count;
    e->accounts[e->account_count++]=account;
    e->has_deals=e->has_negotiation=1;
    e->revision++;
    return 0;
}

uint16_t account_create(market_store *s, const mcm_login_request *request, uint32_t *id)
{
    return create_account(s, request->student_id, request->password, id);
}

uint16_t account_create_student(market_store *s, const char name[16], uint32_t *id)
{
    return create_account(s, name, NULL, id);
}

uint16_t account_verify(const market_store *s, const mcm_login_request *request, uint32_t *id)
{
    if (!s) return MCM_STATUS_INVALID_CREDENTIALS;
    const mcm_enhanced *e=&s->enhanced;
    size_t i=find_account(e,request->student_id);
    if (i==e->account_count) return MCM_STATUS_INVALID_CREDENTIALS;
    uint8_t calculated[32];
    const mcm_local_account *account=&e->accounts[i];
    static const uint8_t no_salt[16]={0}, no_verifier[32]={0};
    if (!memcmp(account->salt,no_salt,sizeof no_salt) &&
        !memcmp(account->verifier,no_verifier,sizeof no_verifier))
        return MCM_STATUS_INVALID_CREDENTIALS;
    if (!derive(request->password,account->salt,calculated)) return MCM_STATUS_INTERNAL_ERROR;
    volatile uint8_t difference=0;
    for (size_t j=0;j<sizeof calculated;j++) difference|=calculated[j]^account->verifier[j];
    if (difference) return MCM_STATUS_INVALID_CREDENTIALS;
    *id=MCM_FIRST_LOCAL_USER+(uint32_t)i;
    return 0;
}
